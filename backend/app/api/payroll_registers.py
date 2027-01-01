"""Payroll > Registers: day by day attendance, and the registers and forms under the Karnataka Shops Act. Same permission as the rest of Payroll."""

import io
import zipfile
from datetime import date, datetime, timezone
from fractions import Fraction as F
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.payroll import _client, _file, _keep, _log, _save, _upload
from app.api.payroll_leave import _cost
from app.core.deps import Ctx, current_ctx
from app.models import Client, PayAttendance, PayEmployee, PayLine, PayMonth, PaySettings
from app.payroll import engine as g
from app.payroll import forms, sheets
from app.payroll import leave as lv
from app.payroll import registers as rg
from app.payroll import rules as R
from app.payroll import service as sv
from app.portal import files

router = APIRouter(prefix="/api/payroll", tags=["payroll registers"])
PDF = "application/pdf"


def _reg(ctx: Ctx, c: Client) -> dict:
    s = ctx.db.scalar(select(PaySettings).where(PaySettings.client_id == c.id))
    return {**rg.DEFAULTS, **(((s.data if s else None) or {}).get("registers") or {})}


def _change(ctx: Ctx, c: Client, new) -> dict:
    """new: a dict, or a function of what is there. One change at a time."""
    ctx.db.scalar(select(Client.id).where(Client.id == c.id).with_for_update())
    ctx.db.scalar(select(PaySettings).where(PaySettings.client_id == c.id).execution_options(populate_existing=True))
    was = _reg(ctx, c)
    _keep(ctx, c, {"registers": {**was, **(new(was) if callable(new) else new)}})
    return was


def _shops(ctx: Ctx, c: Client) -> dict:
    reg = _reg(ctx, c)
    if reg["law"] != "shops":
        raise HTTPException(409, "This company is marked as not under the Karnataka Shops Act. Change it on the Registers page first.")
    return reg


def _book(ctx: Ctx, c: Client, month: date) -> lv.Book:
    """The company's leave, or only its weekly off when leave is not started."""
    s = lv.setup(ctx.db, c.id)
    return lv.book(ctx.db, c) or lv.Book(month, s["year_start"], set(s["weekly_off"]), s["sat24"], {date.fromisoformat(h["on"]) for h in s["holidays"]}, {})


def _here(ctx: Ctx, c: Client, month: date) -> list[PayEmployee]:
    return [e for e in sv.on_rolls(ctx.db, c.id, month) if e.state == rg.STATE]


def _att(ctx: Ctx, c: Client, month: date, lock: bool = False) -> PayAttendance | None:
    q = select(PayAttendance).where(PayAttendance.client_id == c.id, PayAttendance.month == month)
    return ctx.db.scalar(q.with_for_update() if lock else q)


def _state(ctx: Ctx, c: Client, month: date) -> tuple[PayAttendance | None, lv.Book, list[PayEmployee], dict, str]:
    """(the month, leave, people, the days as they are now, open | changed | confirmed)."""
    a, b, people = _att(ctx, c, month), _book(ctx, c, month), _here(ctx, c, month)
    now = rg.grid(b, people, month, a.marks if a else {})
    full = {str(i): x["days"] for i, x in now.items()}
    return a, b, people, now, "open" if a is None or a.days is None else "confirmed" if rg.same(a.days, full) else "changed"


def _ended(month: date) -> bool:
    return g.ends(month)[1] <= date.today()


# ---- the page ---------------------------------------------------------------------------------------------------------------------
@router.get("/clients/{cid}/registers")
def see(cid: int, month: str, ctx: Ctx = Depends(current_ctx)):
    c, when = _client(ctx, cid), sv.month_of(month)
    reg, s = _reg(ctx, c), sv.settings(ctx.db, c)
    _, _, people, _, state = _state(ctx, c, when)
    m = sv.month_row(ctx.db, c, when)
    started = lv.setup(ctx.db, c.id)["from"]
    return {"law": reg["law"], "hours": reg["hours"], "employer": reg["employer"], "employer_address": reg["employer_address"], "company": s["name"], "address": s["address"], "people": len(people),
            "others": len(sv.on_rolls(ctx.db, c.id, when)) - len(people), "attendance": state, "ended": _ended(when), "approved": bool(m and m.status == "approved"), "leave": bool(started and started <= when.isoformat()),
            "ready": {f: sum(not rg.lacks(e, f) for e in people) for f in rg.NEEDS}, "missing": [{"id": e.id, "code": e.code, "name": e.name, "lacks": [rg.WORDS[k] for k in x]} for e in people if (x := rg.lacks(e))],
            "files": {k: v["filename"] for k, v in reg["files"].items()}, "board": reg["board"]}


class SetIn(BaseModel):
    law: Literal["shops", "codes"]
    hours: float = Field(8, gt=0, le=12, allow_inf_nan=False)
    employer: str = Field("", max_length=200)
    employer_address: str = Field("", max_length=300)


@router.put("/clients/{cid}/registers")
def put(cid: int, body: SetIn, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare")
    _change(ctx, c, {**body.model_dump(), "employer": body.employer.strip(), "employer_address": " ".join(body.employer_address.split())})
    _log(ctx, "registers", c, "client", c.id, law=body.law, hours=body.hours)
    return {"ok": True}


class DetailIn(BaseModel):
    id: int
    father: str | None = Field(None, max_length=120)
    address: str | None = Field(None, max_length=300)
    designation: str | None = Field(None, max_length=80)
    gender: Literal["", "M", "F", "O"] | None = None
    dob: date | None = None


class DetailsIn(BaseModel):
    rows: list[DetailIn] = Field(max_length=5000)


@router.put("/clients/{cid}/registers/details")
def put_details(cid: int, body: DetailsIn, ctx: Ctx = Depends(current_ctx)):
    """Names and addresses for many employees at once. What is left out stays as it is."""
    c = _client(ctx, cid, "prepare")
    people = {e.id: e for e in ctx.db.scalars(select(PayEmployee).where(PayEmployee.client_id == c.id).with_for_update())}
    for r in body.rows:
        if r.id not in people:
            raise HTTPException(404, "An employee is not there any more. Open the page again.")
        new = {k: " ".join(x.split()) for k in ("father", "address", "designation", "gender") if (x := getattr(r, k)) is not None}
        if r.dob:
            if r.dob >= people[r.id].joined:
                raise HTTPException(400, f"{people[r.id].name}: the date of birth is after the joining day")
            new["dob"] = r.dob.isoformat()
        people[r.id].data = {**(people[r.id].data or {}), **new}
    _log(ctx, "employees_details", c, "client", c.id, employees=len(body.rows))
    return {"ok": True}


@router.get("/clients/{cid}/registers/details")
def see_details(cid: int, month: str, ctx: Ctx = Depends(current_ctx)):
    c, when = _client(ctx, cid), sv.month_of(month)
    return [{"id": e.id, "code": e.code, "name": e.name, "father": (e.data or {}).get("father") or "", **{k: (e.data or {}).get(k) or "" for k in ("address", "designation", "gender", "dob")}} for e in _here(ctx, c, when)]


# ---- attendance, day by day -------------------------------------------------------------------------------------------------------
@router.get("/clients/{cid}/registers/days")
def see_days(cid: int, month: str, ctx: Ctx = Depends(current_ctx)):
    c, when = _client(ctx, cid), sv.month_of(month)
    a, b, people, now, state = _state(ctx, c, when)
    shown = {int(i): x for i, x in a.days.items()} if a and state == "confirmed" else {i: x["days"] for i, x in now.items()}
    pay = {r["employee_id"]: float(r["off"]) for r in sv.work_out(ctx.db, c, when, sv.month_row(ctx.db, c, when))}
    rows = [{"id": e.id, "code": e.code, "name": e.name, "days": shown[e.id], "fixed": now[e.id]["fixed"], "overtime": float((a.overtime if a else {}).get(str(e.id)) or 0), "unpaid": pay.get(e.id)} for e in people]
    return {"rows": rows, "state": state, "ended": _ended(when), "confirmed_by": a.confirmed_by if a else None, "confirmed_at": a.confirmed_at if a else None, "legend": rg.legend([r["days"] for r in rows], b.types),
            "weekdays": [when.replace(day=i + 1).weekday() for i in range(g.ends(when)[1].day)], "leave": bool(b.types)}


class DayRow(BaseModel):
    id: int
    marks: dict[int, Literal["P", "A", "½A", "WO", "H"]] = Field(default={}, max_length=31)
    overtime: float = Field(0, ge=0, le=400, allow_inf_nan=False)


class DaysIn(BaseModel):
    rows: list[DayRow] = Field(max_length=5000)
    confirm: bool = False


def _mark(ctx: Ctx, c: Client, when: date, rows: list[DayRow], confirm: bool) -> PayAttendance:
    """Adds these marks to those that are there. A month that was confirmed has to be confirmed again."""
    if confirm and not _ended(when):
        raise HTTPException(409, f"{when:%B %Y} is not over yet. Confirm its attendance after the last day.")
    ctx.db.scalar(select(Client.id).where(Client.id == c.id).with_for_update())
    a, b, people = _att(ctx, c, when, lock=True), _book(ctx, c, when), _here(ctx, c, when)
    if a is None:
        a = PayAttendance(firm_id=c.firm_id, client_id=c.id, month=when, marks={}, overtime={})
        ctx.db.add(a)
    on = {e.id for e in people}
    usual = rg.grid(b, people, when, {})
    marks, over = {k: v for k, v in (a.marks or {}).items()}, dict(a.overtime or {})
    for r in rows:
        if r.id not in on:
            raise HTTPException(409, "An employee is not on the rolls this month any more. Open the page again.")
        mine = {**marks.get(str(r.id), {})}
        for d, code in r.marks.items():
            if not 1 <= d <= len(usual[r.id]["days"]):
                raise HTTPException(400, "Choose a day of this month")
            mine.pop(str(d), None)
            if not usual[r.id]["fixed"][d - 1] and usual[r.id]["days"][d - 1] != code:
                mine[str(d)] = code
        marks[str(r.id)], over[str(r.id)] = mine, r.overtime
    a.marks, a.overtime = {k: v for k, v in marks.items() if v}, {k: v for k, v in over.items() if v}
    a.days = {str(i): x["days"] for i, x in rg.grid(b, people, when, a.marks).items()} if confirm else None
    a.confirmed_by, a.confirmed_at = (ctx.user.name, datetime.now(timezone.utc)) if confirm else (None, None)
    _save(ctx, "Someone else saved this month just now. Open the page again.")
    return a


@router.put("/clients/{cid}/registers/days")
def put_days(cid: int, month: str, body: DaysIn, ctx: Ctx = Depends(current_ctx)):
    c, when = _client(ctx, cid, "prepare"), sv.month_of(month)
    a = _mark(ctx, c, when, body.rows, body.confirm)
    _log(ctx, "days_confirm" if body.confirm else "days", c, "pay_attendance", a.id, month=month)
    return {"ok": True}


def _cols(n: int) -> list[tuple[str, str]]:
    return [("code", "Employee number"), ("name", "Name"), *((str(i), str(i)) for i in range(1, n + 1)), ("overtime", "Overtime hours")]


@router.get("/clients/{cid}/registers/days.xlsx")
def days_sheet(cid: int, month: str, ctx: Ctx = Depends(current_ctx)):
    c, when = _client(ctx, cid), sv.month_of(month)
    a, _, people, now, _ = _state(ctx, c, when)
    rows = [[e.code, e.name, *now[e.id]["days"], (a.overtime if a else {}).get(str(e.id))] for e in people]
    return _file(sheets.plain_sheet("Attendance", [h for _, h in _cols(g.ends(when)[1].day)], rows), f"Daily attendance {month} {c.name}.xlsx")


SAME = {"PRESENT": "P", "ABSENT": "A", "HD": "½A", "0.5": "½A", "1/2": "½A", "½": "½A", "HA": "½A", "W": "WO", "OFF": "WO"}


@router.post("/clients/{cid}/registers/days-upload")
async def upload_days(cid: int, month: str, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    """Marks from the sheet, all rows or none. An empty day leaves what is there."""
    c, when = _client(ctx, cid, "prepare"), sv.month_of(month)
    try:
        rows = sheets._rows(await _upload(file), _cols(g.ends(when)[1].day))
    except sheets.Unreadable as exc:
        raise HTTPException(400, str(exc)) from exc
    a, _, people, now, _ = _state(ctx, c, when)
    who, bad, new, seen = {e.code.lower(): e for e in people}, [] if rows else ["The sheet is empty"], [], set()
    for n, r in rows:
        e = who.get(sheets._text(r.get("code")).lower())
        if e is None or e.id in seen:
            bad.append(f"Row {n}: " + ("this employee is there twice" if e else "employee number not found"))
            continue
        seen.add(e.id)
        marks = {}
        for i, (is_now, fixed) in enumerate(zip(now[e.id]["days"], now[e.id]["fixed"]), 1):
            t = sheets._text(r.get(str(i))).upper()
            t = SAME.get(t, t)
            if not t or t == is_now:
                continue
            if fixed:
                bad.append(f"Row {n}, day {i}: " + ("not in service on this day" if is_now == "-" else "on leave. Change it under Leave"))
            elif t not in rg.HAND:
                bad.append(f"Row {n}, day {i}: “{t[:12]}” is not one of P, A, HD, WO or H. Leave is added under Leave")
            else:
                marks[i] = t
        try:
            over = float(sheets._money(r.get("overtime"))) if r.get("overtime") not in (None, "") else float((a.overtime if a else {}).get(str(e.id)) or 0)
            if over > 400:
                raise ValueError("overtime is over 400 hours")
            new.append(DayRow(id=e.id, marks=marks, overtime=over))
        except ValueError as exc:
            bad.append(f"Row {n}: {exc}")
    if bad:
        raise HTTPException(400, "Nothing was saved. " + " · ".join(bad[:15]) + (f" · and {len(bad) - 15} more" if len(bad) > 15 else ""))
    a = _mark(ctx, c, when, new, False)
    _log(ctx, "days_upload", c, "pay_attendance", a.id, month=month, employees=len(new))
    return {"employees": len(new)}


# ---- the forms ------------------------------------------------------------------------------------------------------------------------
def _t_rows(ctx: Ctx, c: Client, when: date, reg: dict) -> tuple[list[dict], list, str]:
    m = sv.month_row(ctx.db, c, when)
    if m is None or m.status != "approved":
        raise HTTPException(409, f"Approve the salary of {when:%B %Y} under Monthly pay first, so that Form T shows what was paid.")
    a, b, people, _, state = _state(ctx, c, when)
    if state != "confirmed":
        raise HTTPException(409, "Leave or employees have changed since the attendance was confirmed. Check it under Daily attendance and confirm again." if state == "changed" else f"Confirm the attendance of {when:%B %Y} under Daily attendance first.")
    rows = [r for r in sv.work_out(ctx.db, c, when, m) if r["state"] == rg.STATE]
    if not rows:
        raise HTTPException(409, f"Nobody was paid in {rg.STATE} this month")
    made = rg.form_t(rows, {e.id: e for e in people}, a.days, a.overtime or {}, reg["hours"])
    return made, rg.legend([r["days"] for r in made], b.types), a.confirmed_by or ""


def _leave_pages(ctx: Ctx, c: Client, when: date) -> list[tuple[dict, dict]]:
    b = lv.book(ctx.db, c)
    if b is None or when < b.start:
        raise HTTPException(409, "Start leave for this company first, under Leave. Forms F and H are filled from it." if b is None else f"Leave is kept here from {b.start:%B %Y}")
    paid = {m: datetime.fromisoformat(d["bank"]["at"]).date() for m, d in ctx.db.execute(select(PayMonth.month, PayMonth.done).where(PayMonth.client_id == c.id, PayMonth.status == "approved")) if (d or {}).get("bank")}
    basis = sv.settings(ctx.db, c)["day_basis"]
    return [(sv.person(e, False), rg.leave_page(b, e, when, paid, lambda e, n, m: _cost(e, F(n), m, basis))) for e in _here(ctx, c, when)]


def _some(rows: list, what: str) -> list:
    if not rows:
        raise HTTPException(409, f"There is no employee in {rg.STATE} this month, so there is no {what}")
    return rows


def _form(ctx: Ctx, c: Client, key: str, when: date) -> tuple[bytes, str, str]:
    reg, s, tag = _shops(ctx, c), sv.settings(ctx.db, c), f"{c.name} {when:%b %Y}"
    off = lv.setup(ctx.db, c.id)
    if key in ("t", "t-sheet"):
        rows, legend, who = _t_rows(ctx, c, when, reg)
        return (forms.form_t(s, reg, when, rows, legend, who), f"Form T {tag}.pdf", PDF) if key == "t" else (forms.form_t_sheet(s, when, rows), f"Form T {tag}.xlsx", sheets.XLSX)
    if key in ("f", "h"):
        return forms.leave_book(s, key.upper(), _some(_leave_pages(ctx, c, when), "leave register"), when), f"Form {key.upper()} {tag}.pdf", PDF
    if key == "q":
        return forms.form_q(s, reg, _some([sv.person(e, False) for e in _here(ctx, c, when)], "appointment order"), off["weekly_off"], off["sat24"]), f"Form Q {tag}.pdf", PDF
    if key == "p":
        return forms.form_p(s, off["weekly_off"], off["sat24"]), f"Form P {c.name}.pdf", PDF
    if key == "visit":
        return forms.visit_book(s), f"Visit book {c.name}.pdf", PDF
    raise HTTPException(404, "Form not found")


@router.get("/clients/{cid}/registers/form/{key}")
def form(cid: int, key: str, month: str, employee: int | None = None, ctx: Ctx = Depends(current_ctx)):
    c, when = _client(ctx, cid), sv.month_of(month)
    if key == "q" and employee:
        reg, off, e = _shops(ctx, c), lv.setup(ctx.db, c.id), ctx.db.get(PayEmployee, employee)
        if e is None or e.client_id != c.id:
            raise HTTPException(404, "Employee not found")
        data, name, kind = forms.form_q(sv.settings(ctx.db, c), reg, [sv.person(e, False)], off["weekly_off"], off["sat24"]), f"Form Q {e.code} {e.name}.pdf", PDF
    elif key == "month":
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
            for k in ("t", "t-sheet", "f", "h"):
                if k in ("f", "h") and not lv.setup(ctx.db, c.id)["from"]:
                    continue
                made = _form(ctx, c, k, when)
                z.writestr(made[1].replace("/", " "), made[0])
        data, name, kind = b.getvalue(), f"Registers {c.name} {when:%b %Y}.zip", "application/zip"
    else:
        data, name, kind = _form(ctx, c, key, when)
    _log(ctx, "register_download", c, "client", c.id, form=key, month=month)
    return _file(data, name, kind)


# ---- what is put up at the company -------------------------------------------------------------------------------------------------------
@router.post("/clients/{cid}/registers/files/{key}")
def add_file(cid: int, key: Literal["certificate", "extracts"], background: BackgroundTasks, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare")
    name, data = files.read_now(file)
    if not name.lower().endswith((".pdf", ".png", ".jpg", ".jpeg")):
        raise HTTPException(400, "Send a PDF or a photo (JPG or PNG)")
    kept = files.save(c.firm_id, name, data)
    was = _change(ctx, c, lambda r: {"files": {**r["files"], key: {"filename": kept["filename"], "storage_key": kept["storage_key"]}}})
    background.add_task(files.remove, [(was["files"].get(key) or {}).get("storage_key")])
    _log(ctx, "register_file", c, "client", c.id, what=key)
    return {"ok": True}


@router.get("/clients/{cid}/registers/files/{key}")
def get_file(cid: int, key: str, ctx: Ctx = Depends(current_ctx)):
    f = _reg(ctx, _client(ctx, cid))["files"].get(key)
    if not f:
        raise HTTPException(404, "No file yet")
    return files.send(f["filename"], f["storage_key"])


@router.delete("/clients/{cid}/registers/files/{key}")
def drop_file(cid: int, key: str, background: BackgroundTasks, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare")
    was = _change(ctx, c, lambda r: {"files": {k: v for k, v in r["files"].items() if k != key}})
    background.add_task(files.remove, [(was["files"].get(key) or {}).get("storage_key")])
    _log(ctx, "register_file_delete", c, "client", c.id, what=key)
    return {"ok": True}


class BoardIn(BaseModel):
    checked: bool


@router.put("/clients/{cid}/registers/board")
def board(cid: int, body: BoardIn, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare")
    _change(ctx, c, {"board": {"by": ctx.user.name, "at": datetime.now(timezone.utc).isoformat()} if body.checked else None})
    _log(ctx, "register_board", c, "client", c.id, checked=body.checked)
    return {"ok": True}


# ---- the annual return ---------------------------------------------------------------------------------------------------------------------
def _year(year: int) -> int:
    if not R.FIRST_MONTH.year <= year <= date.today().year:
        raise HTTPException(400, "Choose a year")
    return year


def _annual(ctx: Ctx, c: Client, year: int, reg: dict, typed: dict) -> dict:
    until = min(date(year, 12, 1), date.today().replace(day=1))
    people = list(ctx.db.scalars(select(PayEmployee).where(PayEmployee.client_id == c.id, PayEmployee.state == rg.STATE).order_by(PayEmployee.code)))
    a, z = date(year, 1, 1), date(year, 12, 31)
    seen = {x.month: (x.days, x.overtime or {}) for x in ctx.db.scalars(select(PayAttendance).where(PayAttendance.client_id == c.id, PayAttendance.month.between(a, z), PayAttendance.confirmed_at.is_not(None)))}
    wages: dict[date, dict[int, int]] = {m: {} for m in ctx.db.scalars(select(PayMonth.month).where(PayMonth.client_id == c.id, PayMonth.status == "approved", PayMonth.month.between(a, z)))}
    for m, eid, r in ctx.db.execute(select(PayMonth.month, PayLine.employee_id, PayLine.result).join(PayLine, PayLine.month_id == PayMonth.id).where(PayMonth.client_id == c.id, PayMonth.status == "approved", PayMonth.month.between(a, z), PayLine.result.is_not(None))):
        if r["state"] == rg.STATE:
            wages[m][eid] = r["gross"]
    return rg.annual(year, people, lv.book(ctx.db, c), seen, wages, typed, reg["hours"], until)


@router.get("/clients/{cid}/registers/return")
def see_return(cid: int, year: int, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid)
    reg = _shops(ctx, c)
    typed = reg["returns"].get(str(_year(year)), {})
    last = reg["returns"].get(str(year - 1), {})  # what rarely changes is offered from the year before
    return {**_annual(ctx, c, year, reg, typed), "typed": typed or {k: v for k, v in last.items() if k in ("nature", "registered_office", "phone", "email", "manager", "manager_post", "manager_address", "manager_phone", "manager_email", "canteen", "creche", "rest_room", "transport")},
            "years": list(range(R.FIRST_MONTH.year, date.today().year + 1)), "due": f"{year + 1}-01-31", "sections": [{"title": t, "fields": [{"key": k, "label": n, "kind": kind} for k, n, kind in fs]} for t, fs in rg.RETURN],
            "before": [{"key": k, "label": n, "kind": "number"} for k, n in rg.BEFORE]}


class ReturnIn(BaseModel):
    typed: dict[str, str | float | None]


@router.put("/clients/{cid}/registers/return")
def put_return(cid: int, year: int, body: ReturnIn, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare")
    _shops(ctx, c)
    _year(year)
    new: dict = {}
    for k, v in body.typed.items():
        kind = rg.KEYS.get(k)
        if kind is None or v in (None, ""):
            continue
        if kind == "number":
            try:
                v = float(v)
            except (TypeError, ValueError):
                v = -1.0
            if not 0 <= v <= 1e12:
                raise HTTPException(400, "Type a number, 0 or more")
        elif kind == "yesno" and v not in ("yes", "no"):
            raise HTTPException(400, "Choose Yes or No")
        new[k] = str(v).strip()[:600] if kind == "text" else v
    _change(ctx, c, lambda r: {"returns": {**r["returns"], str(year): new}})
    _log(ctx, "register_return", c, "client", c.id, year=year)
    return {"ok": True}


@router.get("/clients/{cid}/registers/return.pdf")
def return_pdf(cid: int, year: int, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid)
    reg = _shops(ctx, c)
    typed = reg["returns"].get(str(_year(year)), {})
    _log(ctx, "register_download", c, "client", c.id, form="u", year=year)
    return _file(forms.form_u(sv.settings(ctx.db, c), reg, year, _annual(ctx, c, year, reg, typed), typed), f"Form U {year} {c.name}.pdf", PDF)
