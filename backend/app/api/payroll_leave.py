"""Payroll > Leave: types of leave, holidays, balances, leave taken, and loss of pay. Same rule as the rest of Payroll: only its own permission opens it."""

from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction as F
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.api.payroll import _client, _employee, _file, _keep, _log, _open_month, _save, _upload
from app.core.deps import Ctx, current_ctx, visible_client_ids
from app.models import Client, PayEmployee, PayLeave, PayLeaveCredit, PayLeaveType, PayMonth, PaySettings
from app.payroll import engine as g
from app.payroll import leave as lv
from app.payroll import service as sv
from app.payroll import sheets

router = APIRouter(prefix="/api/payroll", tags=["payroll leave"])
MANY = 5000


def _book(ctx: Ctx, c: Client) -> lv.Book:
    b = lv.book(ctx.db, c)
    if b is None:
        raise HTTPException(409, "Start leave for this company first")
    return b


def _people(ctx: Ctx, c: Client) -> dict[int, PayEmployee]:
    return {e.id: e for e in ctx.db.scalars(select(PayEmployee).where(PayEmployee.client_id == c.id).order_by(PayEmployee.code))}


def _type(t: PayLeaveType) -> dict:
    return {"id": t.id, "name": t.name, "off": t.off, **lv.RULE, **t.data}


def _others(ctx: Ctx, c: Client) -> list[dict]:
    ids = visible_client_ids(ctx, "payroll")
    q = select(Client.id, Client.name).where(Client.id != c.id, Client.id.in_(select(PayLeaveType.client_id)), *([Client.id.in_(ids)] if ids is not None else [])).order_by(Client.name)
    return [{"id": i, "name": n} for i, n in ctx.db.execute(q)]


def _cost(e: PayEmployee, days: F, month: date, basis: str) -> int:
    """About what the days come to, for the screen. The salary itself is worked out in Monthly pay."""
    got = g.salary_of([{"from": s.starts, "parts": s.parts} for s in e.salaries], *g.ends(month))
    full = sum(F(str(p["amount"])) for p in got[-1][1]) if got else F(0)
    n = full * days / (g.ends(month)[1].day if basis == "calendar" else int(basis))
    return int(n + F(1, 2))


def _entry(b: lv.Book, e: PayEmployee, x: PayLeave, m: dict, basis: str, closed: set[date]) -> dict:
    when = x.start.replace(day=1)
    return {"id": x.id, "employee_id": e.id, "code": e.code, "name": e.name, "type_id": x.type_id, "type": b.types[x.type_id].name, "also_id": x.also_id, "also": b.types[x.also_id].name if x.also_id else None,
            "start": x.start, "end": x.end, "month": f"{when:%Y-%m}", "days": lv.num(x.days), "paid": lv.num(m["paid"]), "paid_also": lv.num(m["also"]), "over": lv.num(m["over"]), "waived": lv.num(m["waived"]),
            "lop": lv.num(m["lop"]), "left_before": lv.num(m["before"][x.type_id]) if x.type_id in m["before"] else None, "cut": _cost(e, m["lop"], when, basis), "kept": _cost(e, m["waived"], when, basis),
            "asked": lv.num(x.waived or 0), "reason": x.reason or "", "waived_by": x.waived_by or "", "note": x.note or "", "locked": when in closed}


def _closed(ctx: Ctx, c: Client) -> set[date]:
    return set(ctx.db.scalars(select(PayMonth.month).where(PayMonth.client_id == c.id, PayMonth.status == "approved")))


@router.get("/clients/{cid}/leave")
def see(cid: int, month: str, ctx: Ctx = Depends(current_ctx)):
    c, when = _client(ctx, cid), sv.month_of(month)
    s, people, closed = lv.setup(ctx.db, c.id), _people(ctx, c), _closed(ctx, c)
    b = lv.book(ctx.db, c)
    base = {"started": b is not None, "setup": s, "others": _others(ctx, c), "locked": when in closed, "people": [{"id": e.id, "code": e.code, "name": e.name, "left": e.left} for e in people.values()]}
    if b is None:
        return {**base, "types": [], "entries": [], "later": []}
    basis, rows = sv.settings(ctx.db, c)["day_basis"], []
    for eid, xs in b.leaves.items():
        last = max(x.start for x in xs).replace(day=1)
        if last >= when:
            _, met = lv.walk(b, people[eid], last)
            rows += [_entry(b, people[eid], x, m, basis, closed) for x, m in met.items() if x.start >= when]
    rows.sort(key=lambda r: (r["start"], r["code"]))
    return {**base, "types": [_type(t) for t in b.types.values()], "entries": [r for r in rows if r["month"] == month], "later": [r for r in rows if r["month"] > month]}


# ---- starting, and what the company has ------------------------------------------------------------------------------------
class Holiday(BaseModel):
    on: date
    name: str = Field("", max_length=60)


class SetupIn(BaseModel):
    start: str  # the first month kept here
    year_start: Literal[1, 4, 7, 10] = 1
    weekly_off: list[int] = Field([6], max_length=7)
    sat24: bool = False


class StartIn(SetupIn):
    copy_from: int | None = None


def _checked(ctx: Ctx, c: Client, body: SetupIn) -> dict:
    when = sv.month_of(body.start)
    if any(not 0 <= d <= 6 for d in body.weekly_off) or len(set(body.weekly_off)) == 7:
        raise HTTPException(400, "Choose the weekly off")
    first = ctx.db.scalar(select(func.min(PayLeave.start)).where(PayLeave.client_id == c.id))
    if first and first < when:
        raise HTTPException(409, f"There is leave from {first:%d-%b-%Y} here, so leave can't start later than that month")
    return {"from": when.isoformat(), "year_start": body.year_start, "weekly_off": sorted(set(body.weekly_off)), "sat24": body.sat24}


def _add_types(ctx: Ctx, c: Client, rows: list[tuple[str, dict]]) -> int:
    have = {n.lower() for n in ctx.db.scalars(select(PayLeaveType.name).where(PayLeaveType.client_id == c.id))}
    new = [(n, d) for n, d in rows if n.lower() not in have]
    for n, d in new:
        ctx.db.add(PayLeaveType(firm_id=c.firm_id, client_id=c.id, name=n, data=d))
        ctx.db.flush()  # one by one, so that they stay in this order
    return len(new)


def _from_other(ctx: Ctx, c: Client, oid: int) -> tuple[list[tuple[str, dict]], list[dict]]:
    o = _client(ctx, oid)
    rows = [(t.name, t.data) for t in ctx.db.scalars(select(PayLeaveType).where(PayLeaveType.client_id == o.id, PayLeaveType.off.is_(False)).order_by(PayLeaveType.id))]
    if not rows or o.id == c.id:
        raise HTTPException(404, "That company has no types of leave")
    return rows, lv.setup(ctx.db, o.id)["holidays"]


@router.post("/clients/{cid}/leave/start")
def start(cid: int, body: StartIn, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare")
    ctx.db.scalar(select(Client.id).where(Client.id == c.id).with_for_update())
    if lv.setup(ctx.db, c.id)["from"]:
        raise HTTPException(409, "Leave is already started for this company. Open the page again.")
    s = _checked(ctx, c, body)
    rows, days = _from_other(ctx, c, body.copy_from) if body.copy_from else (lv.STANDARD, [])
    _add_types(ctx, c, rows)
    _keep(ctx, c, {"leave": {**s, "holidays": days}})
    _log(ctx, "leave_start", c, "client", c.id, start=body.start)
    return {"ok": True}


def _change(ctx: Ctx, c: Client, new: dict) -> None:
    ctx.db.scalar(select(Client.id).where(Client.id == c.id).with_for_update())  # one change at a time
    s = ctx.db.scalar(select(PaySettings).where(PaySettings.client_id == c.id).execution_options(populate_existing=True))
    _keep(ctx, c, {"leave": {**((s.data if s else None) or {}).get("leave", {}), **new}})


@router.put("/clients/{cid}/leave/setup")
def put_setup(cid: int, body: SetupIn, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare")
    _book(ctx, c)
    new = _checked(ctx, c, body)
    _change(ctx, c, new)
    for x in ctx.db.scalars(select(PayLeaveCredit).where(PayLeaveCredit.client_id == c.id, PayLeaveCredit.opening)):
        x.day = date.fromisoformat(new["from"])
    _log(ctx, "leave_setup", c, "client", c.id, **{k: v for k, v in new.items() if k != "from"}, start=body.start)
    return {"ok": True}


class HolidaysIn(BaseModel):
    holidays: list[Holiday] = Field(max_length=300)


@router.put("/clients/{cid}/leave/holidays")
def put_holidays(cid: int, body: HolidaysIn, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare")
    _book(ctx, c)
    days = {h.on: h.name.strip() for h in body.holidays}
    if len(days) < len(body.holidays):
        raise HTTPException(400, "One of these days is there twice")
    _change(ctx, c, {"holidays": [{"on": d.isoformat(), "name": n} for d, n in sorted(days.items())]})
    _log(ctx, "leave_holidays", c, "client", c.id, days=len(days))
    return {"ok": True}


class CopyIn(BaseModel):
    client_id: int


@router.post("/clients/{cid}/leave/copy")
def copy(cid: int, body: CopyIn, ctx: Ctx = Depends(current_ctx)):
    """Adds the types and holidays of another company that are not here yet. Nothing here is changed."""
    c = _client(ctx, cid, "prepare")
    _book(ctx, c)
    rows, theirs = _from_other(ctx, c, body.client_id)
    mine = lv.setup(ctx.db, c.id)["holidays"]
    new = [h for h in theirs if h["on"] not in {m["on"] for m in mine}]
    _change(ctx, c, {"holidays": sorted(mine + new, key=lambda h: h["on"])})
    n = _add_types(ctx, c, rows)
    _log(ctx, "leave_copy", c, "client", c.id, types=n, holidays=len(new))
    return {"types": n, "holidays": len(new)}


class TypeIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    how: Literal["yearly", "monthly", "worked", "hand", "none"]
    days: float = Field(0, ge=0, le=366, allow_inf_nan=False)
    per: int = Field(20, ge=1, le=366)
    part_year: bool = True
    carry: bool = False
    carry_max: float | None = Field(None, ge=0, le=1000, allow_inf_nan=False)
    paid: bool = True
    women: bool = False
    after: int = Field(0, ge=0, le=60)
    all_days: bool = False
    note: str = Field("", max_length=300)
    off: bool = False


def _put_type(ctx: Ctx, c: Client, t: PayLeaveType, body: TypeIn) -> None:
    name = " ".join(body.name.split())
    if not name:
        raise HTTPException(400, "Type the name of the leave")
    if body.how in ("yearly", "monthly") and not body.days:
        raise HTTPException(400, "Type the number of days a year")
    if ctx.db.scalar(select(PayLeaveType.id).where(PayLeaveType.client_id == c.id, func.lower(PayLeaveType.name) == name.lower(), PayLeaveType.id != (t.id or 0))):
        raise HTTPException(409, f"There is already a type of leave called {name}")
    t.name, t.off = name, body.off
    t.data = body.model_dump(exclude={"name", "off"}) | {"note": body.note.strip()}


@router.post("/clients/{cid}/leave/types")
def add_type(cid: int, body: TypeIn, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare")
    _book(ctx, c)
    t = PayLeaveType(firm_id=c.firm_id, client_id=c.id)
    _put_type(ctx, c, t, body)
    ctx.db.add(t)
    _save(ctx, "Someone else added this type just now")
    _log(ctx, "leave_type_add", c, "pay_leave_type", t.id, name=t.name)
    return {"id": t.id}


def _a_type(ctx: Ctx, tid: int) -> tuple[PayLeaveType, Client]:
    t = ctx.db.get(PayLeaveType, tid)
    if t is None:
        raise HTTPException(404, "Type of leave not found")
    return t, _client(ctx, t.client_id, "prepare")


@router.put("/leave-types/{tid}")
def put_type(tid: int, body: TypeIn, ctx: Ctx = Depends(current_ctx)):
    t, c = _a_type(ctx, tid)
    _put_type(ctx, c, t, body)
    _save(ctx, "Someone else changed this type just now")
    _log(ctx, "leave_type", c, "pay_leave_type", t.id, name=t.name, off=t.off)
    return {"ok": True}


@router.delete("/leave-types/{tid}")
def drop_type(tid: int, ctx: Ctx = Depends(current_ctx)):
    t, c = _a_type(ctx, tid)
    if ctx.db.scalar(select(PayLeave.id).where(or_(PayLeave.type_id == t.id, PayLeave.also_id == t.id)).limit(1)) or ctx.db.scalar(select(PayLeaveCredit.id).where(PayLeaveCredit.type_id == t.id).limit(1)):
        raise HTTPException(409, "This type is used, so it can't be deleted. Stop giving it instead.")
    _log(ctx, "leave_type_delete", c, "pay_leave_type", t.id, name=t.name)
    ctx.db.delete(t)
    return {"ok": True}


# ---- leave taken --------------------------------------------------------------------------------------------------------------
class LeaveIn(BaseModel):
    employee_id: int
    type_id: int
    start: date
    end: date
    days: float | None = Field(None, gt=0, le=31, allow_inf_nan=False)  # empty: counted without weekly offs and holidays
    also_id: int | None = None
    waived: float = Field(0, ge=0, le=31, allow_inf_nan=False)
    reason: str = Field("", max_length=200)
    note: str = Field("", max_length=200)


def _pieces(a: date, b: date) -> list[tuple[date, date]]:
    """The dates, cut where a month ends: each month's salary has its own part."""
    out = []
    while a <= b:
        z = min(b, g.ends(a)[1])
        out.append((a, z))
        a = z + timedelta(days=1)
    return out


def _make(b: lv.Book, e: PayEmployee, body: LeaveIn, who: str, old: PayLeave | None = None) -> list[PayLeave]:
    """The entries as they would be, not saved yet. Says what is wrong in words."""
    bad = lambda t: HTTPException(400, t)  # noqa: E731
    t = b.types.get(body.type_id)
    if t is None or (body.also_id and body.also_id not in b.types):
        raise bad("Choose the type of leave")
    if t.off and not (old and old.type_id == t.id):
        raise bad(f"{t.name} is not given any more")
    if body.end < body.start:
        raise bad("The last day is before the first day")
    if body.start < b.start:
        raise bad(f"Leave is kept here from {b.start:%B %Y}")
    if body.end > date.today() + timedelta(days=400):
        raise bad("These dates are too far ahead")
    if body.start < e.joined or (e.left and body.end > e.left):
        raise bad(f"{e.name} " + (f"joined on {e.joined:%d-%b-%Y}" if body.start < e.joined else f"leaves on {e.left:%d-%b-%Y}"))
    if b.rule(t.id)["women"] and (e.data or {}).get("gender") != "F":
        raise bad(f"{t.name} is only for women. Check the gender under Employees.")
    parts = _pieces(body.start, body.end)
    if len(parts) > 1 and (body.days is not None or old):
        raise bad("These dates are in more than one month. " + ("Change this entry inside its month, and add the other month separately." if old else "Leave the number of days empty, or add each month separately."))
    if body.days is not None and (F(str(body.days)) * 2).denominator != 1:
        raise bad("Only whole and half days can be used")
    if body.days is not None and body.days > (body.end - body.start).days + 1:
        raise bad("There are fewer days between these dates")
    if (F(str(body.waived)) * 2).denominator != 1:
        raise bad("Only whole and half days can be waived")
    small = body.days == 0.5 and body.start == body.end
    for x in b.leaves.get(e.id, []):
        if x is not old and x.start <= body.end and x.end >= body.start and not (small and x.days == Decimal("0.5") and x.start == x.end):
            raise bad(f"{e.name} already has {b.types[x.type_id].name.lower()} from {x.start:%d-%b-%Y} to {x.end:%d-%b-%Y}")
    if small and sum(x is not old and x.start == body.start and x.end == body.end for x in b.leaves.get(e.id, [])) > 1:
        raise bad("This day already has two half days")
    out = []
    for a, z in parts:
        n = body.days if body.days is not None else b.count(t.id, a, z)
        if n:
            out.append(PayLeave(firm_id=e.firm_id, client_id=e.client_id, employee_id=e.id, type_id=t.id, also_id=body.also_id if body.also_id != t.id else None, start=a, end=z, days=Decimal(str(n)), waived=Decimal(0),
                                reason="", waived_by="", note=body.note.strip()))
    if not out:
        raise bad("Only weekly offs and holidays are between these dates. If they should count, type the number of days.")
    if body.waived:
        left = F(str(body.waived))
        for x, m in _with(b, e, out, old)[1].items():
            if x in out:
                x.waived = Decimal(str(lv.num(min(left, m["over"]))))
                left -= F(x.waived)
                if x.waived:
                    x.reason, x.waived_by = body.reason.strip(), (old.waived_by if old and F(old.waived) == F(x.waived) and old.reason == body.reason.strip() and old.waived_by else who)
        if left:
            raise bad("More days are waived than there are of loss of pay")
    return out


def _with(b: lv.Book, e: PayEmployee, new: list[PayLeave], old: PayLeave | None):
    xs = [x for x in b.leaves.get(e.id, []) if x is not old] + new
    return lv.walk(b, e, max(x.start for x in xs).replace(day=1), xs)


def _whose(ctx: Ctx, c: Client, eid: int) -> PayEmployee:
    e, k = _employee(ctx, eid)
    if k.id != c.id:
        raise HTTPException(404, "Employee not found")
    return e


@router.post("/clients/{cid}/leave/try")
def try_leave(cid: int, body: LeaveIn, entry: int | None = None, ctx: Ctx = Depends(current_ctx)):
    """What an entry would do, shown while it is typed. Nothing is saved."""
    c = _client(ctx, cid)
    b, e = _book(ctx, c), _whose(ctx, c, body.employee_id)
    old = next((x for x in b.leaves.get(e.id, []) if x.id == entry), None) if entry else None
    new = _make(b, e, body, ctx.user.name, old)
    _, met = _with(b, e, new, old)
    basis = sv.settings(ctx.db, c)["day_basis"]
    first = met[new[0]]["before"]
    return {"entries": [_entry(b, e, x, met[x], basis, _closed(ctx, c)) for x in new], "note": b.rule(body.type_id)["note"],
            "others": [{"id": t, "name": b.types[t].name, "left": lv.num(n)} for t, n in first.items() if t != body.type_id and n and not b.types[t].off and b.rule(t)["paid"]]}


def _lock(ctx: Ctx, c: Client, *days: date) -> None:
    """The months these days are in stay open while the entry is saved. A month too far ahead can't be approved yet, so it needs no lock."""
    for when in sorted({d.replace(day=1) for d in days}):
        if when <= g.add_months(date.today(), 1):
            _open_month(ctx, c, when)


@router.post("/clients/{cid}/leave")
def add(cid: int, body: LeaveIn, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare")
    e = _whose(ctx, c, body.employee_id)
    if body.waived and not body.reason.strip():
        raise HTTPException(400, "Type why the loss of pay is waived")
    ctx.db.refresh(e, with_for_update=True)  # one entry of a person at a time, so that a balance is not used twice
    new = _make(_book(ctx, c), e, body, ctx.user.name)
    _lock(ctx, c, *(x.start for x in new))
    ctx.db.add_all(new)
    ctx.db.flush()
    _log(ctx, "leave_add", c, "pay_employee", e.id, code=e.code, start=body.start, end=body.end, waived=body.waived)
    return {"ids": [x.id for x in new], "months": [f"{x.start:%Y-%m}" for x in new]}


def _one(ctx: Ctx, lid: int) -> tuple[PayLeave, Client]:
    x = ctx.db.get(PayLeave, lid)
    if x is None:
        raise HTTPException(404, "This leave is not there any more")
    return x, _client(ctx, x.client_id, "prepare")


@router.put("/leave/{lid}")
def change(lid: int, body: LeaveIn, ctx: Ctx = Depends(current_ctx)):
    x, c = _one(ctx, lid)
    if body.employee_id != x.employee_id:
        raise HTTPException(400, "The employee of an entry can't be changed. Remove it, and add it for the other person.")
    if body.waived and not body.reason.strip():
        raise HTTPException(400, "Type why the loss of pay is waived")
    e = _whose(ctx, c, x.employee_id)
    ctx.db.refresh(e, with_for_update=True)
    _lock(ctx, c, x.start, body.start)
    b = _book(ctx, c)
    with ctx.db.no_autoflush:
        new = _make(b, e, body, ctx.user.name, x)[0]
    for k in ("type_id", "also_id", "start", "end", "days", "waived", "reason", "waived_by", "note"):
        setattr(x, k, getattr(new, k))
    _log(ctx, "leave_change", c, "pay_employee", e.id, code=e.code, start=body.start, end=body.end, waived=body.waived)
    return {"ok": True}


@router.delete("/leave/{lid}")
def drop(lid: int, ctx: Ctx = Depends(current_ctx)):
    x, c = _one(ctx, lid)
    _lock(ctx, c, x.start)
    _log(ctx, "leave_delete", c, "pay_employee", x.employee_id, start=x.start, end=x.end)
    ctx.db.delete(x)
    return {"ok": True}


# ---- balances -------------------------------------------------------------------------------------------------------------------
@router.get("/clients/{cid}/leave/balances")
def balances(cid: int, month: str, ctx: Ctx = Depends(current_ctx)):
    c, when = _client(ctx, cid), sv.month_of(month)
    b = _book(ctx, c)
    types = [t for t in b.types.values() if b.rule(t.id)["how"] != "none"]
    rows = []
    for e in sv.on_rolls(ctx.db, c.id, when) if when >= b.start else []:
        now, _ = lv.walk(b, e, when)
        opening = {x.type_id: lv.num(x.days) for x in b.credits.get(e.id, []) if x.opening}
        rows.append({"employee_id": e.id, "code": e.code, "name": e.name, "old": e.joined < b.start, "opening": opening,
                     "of": {t.id: {"given": lv.num(lv.half(now[t.id]["given"])), "taken": lv.num(now[t.id]["taken"]), "left": lv.num(lv.half(now[t.id]["left"])) if now[t.id]["left"] >= 0 else lv.num(now[t.id]["left"])} for t in types}})
    names = _people(ctx, c)
    hand = [{"id": x.id, "employee_id": e, "name": names[e].name, "code": names[e].code, "type": b.types[x.type_id].name, "day": x.day, "days": lv.num(x.days), "note": x.note} for e, xs in b.credits.items() for x in xs if not x.opening]
    return {"start": f"{b.start:%Y-%m}", "year": b.year_of(when), "types": [_type(t) for t in types if not t.off or any(r["of"][t.id]["left"] for r in rows)], "rows": rows, "credits": sorted(hand, key=lambda x: x["day"], reverse=True)}


class OpeningIn(BaseModel):
    employee_id: int
    type_id: int
    days: float | None = Field(None, ge=0, le=1000, allow_inf_nan=False)  # empty: the app gives the usual days


class OpeningsIn(BaseModel):
    rows: list[OpeningIn] = Field(max_length=MANY)


def _openings(ctx: Ctx, c: Client, b: lv.Book, rows: list[OpeningIn]) -> None:
    people = _people(ctx, c)
    have = {(x.employee_id, x.type_id): x for xs in b.credits.values() for x in xs if x.opening}
    for r in rows:
        e = people.get(r.employee_id)
        if e is None or r.type_id not in b.types or b.rule(r.type_id)["how"] == "none":
            raise HTTPException(400, "Open the page again: an employee or a type of leave has changed")
        if r.days is not None and (F(str(r.days)) * 2).denominator != 1:
            raise HTTPException(400, f"{e.name}: only whole and half days can be used")
        if r.days is not None and e.joined >= g.add_months(b.start, 1):
            raise HTTPException(400, f"{e.name} joined after leave was started here, so there is no opening balance")
        x = have.pop((r.employee_id, r.type_id), None)
        if r.days is None:
            if x:
                ctx.db.delete(x)
        elif x:
            x.days = Decimal(str(r.days))
        else:
            ctx.db.add(PayLeaveCredit(firm_id=c.firm_id, client_id=c.id, employee_id=e.id, type_id=r.type_id, day=b.start, days=Decimal(str(r.days)), opening=True))
    ctx.db.flush()


@router.put("/clients/{cid}/leave/opening")
def put_opening(cid: int, body: OpeningsIn, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare")
    ctx.db.scalar(select(Client.id).where(Client.id == c.id).with_for_update())
    _openings(ctx, c, _book(ctx, c), body.rows)
    _log(ctx, "leave_opening", c, "client", c.id, entries=len(body.rows))
    return {"ok": True}


class CreditIn(BaseModel):
    employee_id: int
    type_id: int
    day: date
    days: float = Field(ge=-366, le=366, allow_inf_nan=False)
    note: str = Field("", max_length=200)


@router.post("/clients/{cid}/leave/credits")
def add_credit(cid: int, body: CreditIn, ctx: Ctx = Depends(current_ctx)):
    """Days added (or taken away) by hand, such as a compensatory off."""
    c = _client(ctx, cid, "prepare")
    b, e = _book(ctx, c), _whose(ctx, c, body.employee_id)
    if body.type_id not in b.types or b.rule(body.type_id)["how"] == "none":
        raise HTTPException(400, "Choose the type of leave")
    if not body.days or (F(str(body.days)) * 2).denominator != 1:
        raise HTTPException(400, "Type the days, as whole or half days")
    if body.day < max(b.start, e.joined) or body.day > date.today() + timedelta(days=400):
        raise HTTPException(400, f"Choose a day after {max(b.start, e.joined):%d-%b-%Y}, and not too far ahead")
    x = PayLeaveCredit(firm_id=c.firm_id, client_id=c.id, employee_id=e.id, type_id=body.type_id, day=body.day, days=Decimal(str(body.days)), note=body.note.strip())
    ctx.db.add(x)
    ctx.db.flush()
    _log(ctx, "leave_credit", c, "pay_employee", e.id, code=e.code, day=body.day)
    return {"id": x.id}


@router.delete("/leave-credits/{kid}")
def drop_credit(kid: int, ctx: Ctx = Depends(current_ctx)):
    x = ctx.db.get(PayLeaveCredit, kid)
    if x is None:
        raise HTTPException(404, "These days are not there any more")
    c = _client(ctx, x.client_id, "prepare")
    _log(ctx, "leave_credit_delete", c, "pay_employee", x.employee_id, day=x.day)
    ctx.db.delete(x)
    return {"ok": True}


# ---- Excel ----------------------------------------------------------------------------------------------------------------------
TAKEN = [("code", "Employee number"), ("name", "Name"), ("type", "Type of leave"), ("start", "From"), ("end", "To"), ("days", "Days (empty: counted)"), ("note", "Note")]


def _balance_cols(b: lv.Book) -> list[tuple[str, str]]:
    return [("code", "Employee number"), ("name", "Name"), *((str(t.id), t.name) for t in b.types.values() if b.rule(t.id)["how"] != "none" and not t.off)]


@router.get("/clients/{cid}/leave/template.xlsx")
def taken_sheet(cid: int, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid)
    return _file(sheets.leave_template([h for _, h in TAKEN], [t.name for t in _book(ctx, c).types.values() if not t.off]), f"Leave {c.name}.xlsx")


@router.get("/clients/{cid}/leave/opening.xlsx")
def opening_sheet(cid: int, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid)
    b = _book(ctx, c)
    cols = _balance_cols(b)
    have = {(x.employee_id, str(x.type_id)): lv.num(x.days) for xs in b.credits.values() for x in xs if x.opening}
    rows = [[e.code, e.name, *(have.get((e.id, k)) for k, _ in cols[2:])] for e in sv.on_rolls(ctx.db, c.id, b.start)]
    return _file(sheets.plain_sheet("Opening balances", [h for _, h in cols], rows), f"Opening leave balances {c.name}.xlsx")


def _all_or_none(bad: list[str]) -> None:
    if bad:
        raise HTTPException(400, "Nothing was saved. " + " · ".join(bad[:15]) + (f" · and {len(bad) - 15} more" if len(bad) > 15 else ""))


def _read(data: bytes, cols: list[tuple[str, str]]) -> list[tuple[int, dict]]:
    try:
        rows = sheets._rows(data, cols)
    except sheets.Unreadable as exc:
        raise HTTPException(400, str(exc)) from exc
    _all_or_none([] if rows else ["The sheet is empty"])
    return rows


@router.post("/clients/{cid}/leave/upload")
async def upload_taken(cid: int, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    """Adds leave from a sheet, all rows or none. Days over the balance become loss of pay."""
    c = _client(ctx, cid, "prepare")
    rows = _read(await _upload(file), TAKEN)
    ctx.db.scalar(select(Client.id).where(Client.id == c.id).with_for_update())
    b, people = _book(ctx, c), {e.code.lower(): e for e in _people(ctx, c).values()}
    kinds, closed, bad, new = {t.name.lower(): t.id for t in b.types.values()}, _closed(ctx, c), [], []
    for n, r in rows:
        try:
            e, t = people.get(sheets._text(r.get("code")).lower()), kinds.get(sheets._text(r.get("type")).lower())
            a = sheets._day(r.get("start"))
            if e is None or t is None or a is None:
                raise ValueError("employee number not found" if e is None else "type of leave not found" if t is None else "From is needed")
            days = sheets._money(r.get("days"))
            got = _make(b, e, LeaveIn(employee_id=e.id, type_id=t, start=a, end=sheets._day(r.get("end")) or a, days=float(days) or None, note=sheets._text(r.get("note"))[:200]), ctx.user.name)
            if any(x.start.replace(day=1) in closed for x in got):
                raise ValueError("this month is approved and locked")
            b.leaves[e.id] = sorted([*b.leaves.get(e.id, []), *got], key=lambda x: x.start)
            new += got
        except HTTPException as exc:
            bad.append(f"Row {n}: {exc.detail}")
        except ValueError as exc:
            bad.append(f"Row {n}: {exc if 'validation error' not in str(exc) else 'check the number of days'}")
    _all_or_none(bad)
    _lock(ctx, c, *(x.start for x in new))
    ctx.db.add_all(new)
    ctx.db.flush()
    _log(ctx, "leave_upload", c, "client", c.id, entries=len(new))
    return {"added": len(new)}


@router.post("/clients/{cid}/leave/opening-upload")
async def upload_opening(cid: int, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    """Opening balances from a sheet. An empty cell leaves what is there."""
    c = _client(ctx, cid, "prepare")
    data = await _upload(file)
    ctx.db.scalar(select(Client.id).where(Client.id == c.id).with_for_update())
    b, people = _book(ctx, c), {e.code.lower(): e for e in _people(ctx, c).values()}
    cols, bad, new = _balance_cols(b), [], []
    for n, r in _read(data, cols):
        e = people.get(sheets._text(r.get("code")).lower())
        if e is None:
            bad.append(f"Row {n}: employee number not found")
            continue
        for k, name in cols[2:]:
            if r.get(k) not in (None, ""):
                try:
                    new.append(OpeningIn(employee_id=e.id, type_id=int(k), days=float(sheets._money(r[k]))))
                except ValueError:
                    bad.append(f"Row {n}: {name}: type the days as a number")
    _all_or_none(bad)
    _openings(ctx, c, b, new)
    _log(ctx, "leave_opening", c, "client", c.id, entries=len(new))
    return {"employees": len({r.employee_id for r in new})}
