"""Payroll. Salaries are private: a person needs the Payroll permission of the company, which no other access gives."""

import io
import json
import re
import zipfile
from datetime import date, datetime, timezone
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.core.audit import audit
from app.core.crypto import decrypt, encrypt
from app.core import logo
from app.core.deps import Ctx, current_ctx, require, require_firm_admin, visible_client_ids
from app.models import Client, Grant, Org, PayEmployee, PayLeave, PayLeaveCredit, PayLetter, PayLine, PayMonth, PayRule, PaySalary, PaySettings, User, ZohoConnection, ZohoPost
from app.payroll import engine as g
from app.payroll import entry, leave, payslip, sheets, slip, template
from app.payroll import rules as R
from app.payroll import service as sv
from app.portal import files

router = APIRouter(prefix="/api/payroll", tags=["payroll"])
MAX_FILE = 5 * 1024 * 1024


def _client(ctx: Ctx, cid: int, action: str = "view") -> Client:
    require(ctx, cid, "payroll", action)
    return ctx.db.get(Client, cid)


def _log(ctx: Ctx, action: str, c: Client, kind: str, eid, **after) -> None:
    """The audit log is read by people without the Payroll permission, so no amount and no personal number goes into it."""
    audit(ctx.db, ctx.user, f"payroll.{action}", kind, eid, firm_id=c.firm_id, client_id=c.id, after=after or None)


def _save(ctx: Ctx, say: str) -> None:
    try:
        with ctx.db.begin_nested():
            ctx.db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, say) from exc


def _file(data: bytes, name: str, kind: str = sheets.XLSX) -> Response:
    safe = re.sub(r"[^A-Za-z0-9 ._-]", "", name)
    return Response(data, media_type=kind, headers={"Content-Disposition": f'attachment; filename="{safe}"', "Cache-Control": "no-store"})


async def _upload(f: UploadFile) -> bytes:
    data = await f.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise HTTPException(413, "This file is over 5 MB")
    return data


# ---- all companies ------------------------------------------------------------------------------------------------------
@router.get("/companies")
def companies(month: str, ctx: Ctx = Depends(current_ctx)):
    when = sv.month_of(month)
    ids = visible_client_ids(ctx, "payroll")
    q = select(Client).order_by(Client.name)
    if not ctx.is_platform_admin:
        q = q.where(Client.firm_id == ctx.firm_id)
    clients = list(ctx.db.scalars(q if ids is None else q.where(Client.id.in_(ids))))
    heads = sv.headcount(ctx.db, [c.id for c in clients])
    months = {m.client_id: m for m in ctx.db.scalars(select(PayMonth).where(PayMonth.month == when, PayMonth.client_id.in_([c.id for c in clients])))}
    rules = sv.firm_rules(ctx.db, ctx.firm_id) if ctx.firm_id else R.merged([])
    rows, rest = [], []
    for c in clients:
        m = months.get(c.id)
        if not heads.get(c.id) and not m:
            rest.append({"id": c.id, "name": c.name})
            continue
        r = {"id": c.id, "name": c.name, "employees": heads.get(c.id, 0), "status": m.status if m else "open", "stops": 0, "checks": 0, "left": [], "states": []}
        if m and m.status == "approved":
            d = sv.dues(m, rules)
            r.update(employees=m.totals["employees"], left=[x["label"] for x in d if not x["done"]], states=sorted(m.totals["states"]))
        else:
            pay = sv.work_out(ctx.db, c, when, m, rules=rules)
            pts = sv.points(pay)
            r.update(employees=len(pay), stops=sum(p["stop"] for p in pts), checks=sum(not p["stop"] for p in pts), states=sorted({x["state"] for x in pay}))
        rows.append(r)
    return {"companies": rows, "not_started": rest}


# ---- one company's settings ---------------------------------------------------------------------------------------------
class SettingsIn(BaseModel):
    name: str = Field(max_length=200)
    address: str = Field("", max_length=500)
    state: str
    pf_code: str = Field("", max_length=40)
    esi_code: str = Field("", max_length=40)
    pt_no: str = Field("", max_length=40)
    pf_on: bool = True
    esi_on: bool = True
    pt_on: bool = True
    lwf_on: bool = True
    day_basis: Literal["calendar", "30", "26"] = "calendar"
    org_id: int | None = None  # whose books the salary entry goes to


@router.get("/clients/{cid}/settings")
def get_settings(cid: int, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid)
    return {**sv.settings(ctx.db, c), "own_payslip": bool(_own_slip(ctx, c)), "all_states": R.STATES, "part_kinds": [{"kind": k, "name": n, "wages": w} for k, (n, w) in g.PART_KINDS.items()]}


def _keep(ctx: Ctx, c: Client, new: dict) -> None:
    s = ctx.db.scalar(select(PaySettings).where(PaySettings.client_id == c.id))
    if s is None:
        s = PaySettings(firm_id=c.firm_id, client_id=c.id, data={})
        ctx.db.add(s)
    s.data = {**(s.data or {}), **new}
    _save(ctx, "Someone else saved these settings just now. Try again.")


@router.put("/clients/{cid}/settings")
def put_settings(cid: int, body: SettingsIn, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare")
    if body.state not in R.STATES:
        raise HTTPException(400, "Choose the state")
    if body.org_id is not None and body.org_id not in {o.id for o in c.orgs}:
        raise HTTPException(400, "Choose one of this client's companies")
    _keep(ctx, c, body.model_dump(exclude_none=True))
    _log(ctx, "settings", c, "client", c.id, **body.model_dump(include={"pf_on", "esi_on", "pt_on", "lwf_on", "day_basis", "state"}))
    return {"ok": True}


# ---- employees ------------------------------------------------------------------------------------------------------------
class PartIn(BaseModel):
    kind: str
    name: str = Field(min_length=1, max_length=60)
    amount: float = Field(ge=0, le=100_000_000, allow_inf_nan=False)


class EmployeeIn(BaseModel):
    code: str = Field(min_length=1, max_length=30)
    name: str = Field(min_length=1, max_length=120)
    state: str
    joined: date
    left: date | None = None
    designation: str = Field("", max_length=80)
    gender: Literal["", "M", "F", "O"] = ""
    dob: date | None = None
    father: str = Field("", max_length=120)  # or the husband's name, for the registers
    address: str = Field("", max_length=300)
    home_address: str = Field("", max_length=300)  # the permanent one, when it is another
    work: str = Field("", max_length=200)  # the nature of the work
    email: str = Field("", max_length=254)
    mobile: str = Field("", max_length=20)
    pan: str = Field("", max_length=20)
    uan: str = Field("", max_length=20)
    esi_no: str = Field("", max_length=20)
    account: str = Field("", max_length=30)
    ifsc: str = Field("", max_length=20)
    pay_by: Literal["bank", "other"] = "bank"
    pf: bool = True
    pf_on_full: bool = False
    pension: bool = True
    esi: Literal["auto", "yes", "no"] = "auto"
    disability: bool = False
    pt_exempt: bool = False
    min_wage: str = Field("", max_length=200)


class SalaryIn(BaseModel):
    starts: date
    parts: list[PartIn] = Field(min_length=1, max_length=20)


class NewEmployeeIn(EmployeeIn):
    salary: SalaryIn | None = None


def _fill(e: PayEmployee, v: dict) -> None:
    v = {k: x.strip() if isinstance(x, str) else x for k, x in v.items()}
    for k in sv.SECRET:
        v[k] = (v.get(k) or "").replace(" ", "").upper()
    bad = sv.shape_problems(v)
    if v["state"] not in R.STATES:
        bad.append("Choose the state of work")
    if not v["code"] or not v["name"]:
        bad.append("Type the employee number and the name")
    if v.get("left") and v["left"] < v["joined"]:
        bad.append("The last day is before the joining day")
    if v.get("dob") and v["dob"] >= v["joined"]:
        bad.append("The date of birth is after the joining day")
    if bad:
        raise HTTPException(400, ". ".join(bad))
    was = (e.data or {}).get("title_was")
    keep = {"title_was": was} if was and v.get("designation") == e.data.get("designation") else {}
    e.code, e.name, e.state, e.joined, e.left = v["code"], v["name"], v["state"], v["joined"], v.get("left")
    e.data = {k: (x.isoformat() if isinstance(x, date) else x) for k, x in v.items() if k not in (*sv.SECRET, "code", "name", "state", "joined", "left", "salary")} | keep
    e.secret = encrypt(json.dumps({k: v[k] for k in sv.SECRET}))


def _parts(parts: list[PartIn]) -> list[dict]:
    if any(p.kind not in g.PART_KINDS for p in parts):
        raise HTTPException(400, "Choose the kind of each part of the salary")
    if not sum(p.amount for p in parts):
        raise HTTPException(400, "Type the salary")
    if len({(p.kind, p.name.strip().lower()) for p in parts}) < len(parts):
        raise HTTPException(400, "Two parts of the salary have the same name")
    return [{"kind": p.kind, "name": p.name.strip(), "amount": round(p.amount, 2)} for p in parts]


def _employee(ctx: Ctx, eid: int, action: str = "view") -> tuple[PayEmployee, Client]:
    e = ctx.db.get(PayEmployee, eid)
    if e is None:
        raise HTTPException(404, "Employee not found")
    return e, _client(ctx, e.client_id, action)


@router.get("/clients/{cid}/employees")
def employees(cid: int, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid)
    company = sv.settings(ctx.db, c)
    out = []
    for e in ctx.db.scalars(select(PayEmployee).where(PayEmployee.client_id == c.id).order_by(PayEmployee.code)):
        s = sv.secrets(e)
        now = [x for x in e.salaries if x.starts <= date.today()] or e.salaries[:1]
        pf, esi = company["pf_on"] and (e.data or {}).get("pf", True), company["esi_on"] and (e.data or {}).get("esi")
        lacks = [n for n, miss in (("salary", not e.salaries), ("UAN", pf and not s.get("uan")), ("PAN", not s.get("pan")), ("bank account", (e.data or {}).get("pay_by", "bank") == "bank" and not s.get("account")),
                                   ("ESI number", esi == "yes" and not s.get("esi_no"))) if miss]
        out.append({"id": e.id, "code": e.code, "name": e.name, "designation": (e.data or {}).get("designation"), "state": e.state, "joined": e.joined, "left": e.left,
                    "salary": sum(p["amount"] for p in now[-1].parts) if now else None, "lacks": lacks})
    return out


@router.post("/clients/{cid}/employees")
def add_employee(cid: int, body: NewEmployeeIn, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare")
    e = PayEmployee(firm_id=c.firm_id, client_id=c.id)
    _fill(e, body.model_dump())
    if body.salary:
        e.salaries = [PaySalary(firm_id=c.firm_id, client_id=c.id, starts=body.salary.starts, parts=_parts(body.salary.parts))]
    ctx.db.add(e)
    _save(ctx, f"Employee number {body.code} is already used")
    _log(ctx, "employee_add", c, "pay_employee", e.id, code=e.code)
    return {"id": e.id}


@router.get("/employees/{eid}")
def one_employee(eid: int, ctx: Ctx = Depends(current_ctx)):
    e, c = _employee(ctx, eid)
    rows = ctx.db.execute(select(PayMonth.id, PayMonth.month, PayLine.result).join(PayLine, PayLine.month_id == PayMonth.id)
                          .where(PayLine.employee_id == e.id, PayMonth.status == "approved").order_by(PayMonth.month.desc()))
    return {**sv.person(e), "client_id": c.id, "client": c.name, "months": [{"id": i, "month": f"{m:%Y-%m}", "gross": r["gross"], "deductions": r["deductions"], "net": r["net"]} for i, m, r in rows]}


@router.put("/employees/{eid}")
def change_employee(eid: int, body: EmployeeIn, ctx: Ctx = Depends(current_ctx)):
    e, c = _employee(ctx, eid, "prepare")
    before = {**sv.person(e)}
    _fill(e, body.model_dump())
    _save(ctx, f"Employee number {body.code} is already used")
    after = sv.person(e)
    _log(ctx, "employee_change", c, "pay_employee", e.id, code=e.code, changed=sorted(k for k in after if k != "salaries" and after[k] != before.get(k)))
    return {"ok": True}


@router.delete("/employees/{eid}")
def drop_employee(eid: int, ctx: Ctx = Depends(current_ctx)):
    e, c = _employee(ctx, eid, "prepare")
    if ctx.db.scalar(select(PayLine.id).where(PayLine.employee_id == e.id, PayLine.result.is_not(None)).limit(1)):
        raise HTTPException(409, "This employee is in an approved month, so the record must stay. Type the last working day instead.")
    if ctx.db.scalar(select(PayLetter.id).where(PayLetter.employee_id == e.id, PayLetter.status != "draft").limit(1)):
        raise HTTPException(409, "This employee has been given a letter, so the record must stay. Type the last working day instead.")
    ctx.db.execute(delete(PayLetter).where(PayLetter.employee_id == e.id))
    ctx.db.execute(delete(PayLine).where(PayLine.employee_id == e.id))
    ctx.db.execute(delete(PayLeave).where(PayLeave.employee_id == e.id))
    ctx.db.execute(delete(PayLeaveCredit).where(PayLeaveCredit.employee_id == e.id))
    _log(ctx, "employee_delete", c, "pay_employee", e.id, code=e.code)
    ctx.db.delete(e)
    return {"ok": True}


@router.put("/employees/{eid}/salary")
def set_salary(eid: int, body: SalaryIn, ctx: Ctx = Depends(current_ctx)):
    """A salary from a date. The same date again replaces it. Approved months stay as they are."""
    e, c = _employee(ctx, eid, "prepare")
    parts = _parts(body.parts)
    s = next((x for x in e.salaries if x.starts == body.starts), None)
    if s:
        s.parts = parts
    else:
        e.salaries.append(PaySalary(firm_id=c.firm_id, client_id=c.id, starts=body.starts, parts=parts))
    _save(ctx, "Someone else saved this salary just now. Open the page again.")
    _log(ctx, "salary_set", c, "pay_employee", e.id, code=e.code, starts=body.starts)
    return {"ok": True}


@router.delete("/employees/{eid}/salary/{sid}")
def drop_salary(eid: int, sid: int, ctx: Ctx = Depends(current_ctx)):
    e, c = _employee(ctx, eid, "prepare")
    s = next((x for x in e.salaries if x.id == sid), None)
    if s is None:
        raise HTTPException(404, "Salary not found")
    e.salaries.remove(s)
    _log(ctx, "salary_delete", c, "pay_employee", e.id, code=e.code, starts=s.starts)
    return {"ok": True}


class TryIn(BaseModel):
    parts: list[PartIn] = Field(max_length=20)
    state: str
    pf: bool = True
    pf_on_full: bool = False
    pension: bool = True
    esi: Literal["auto", "yes", "no"] = "auto"
    disability: bool = False
    pt_exempt: bool = False
    gender: str = ""


@router.post("/clients/{cid}/try")
def try_salary(cid: int, body: TryIn, ctx: Ctx = Depends(current_ctx)):
    """What a salary gives in a full ordinary month, shown while it is typed. Nothing is saved."""
    c = _client(ctx, cid)
    if body.state not in R.STATES or any(p.kind not in g.PART_KINDS for p in body.parts):
        raise HTTPException(400, "Choose the state and the kind of each part")
    today = date.today().replace(day=1)
    while today.month in (2, 12):  # the months with a yearly extra
        today = g.add_months(today, -1)
    today = max(today, R.FIRST_MONTH)
    e = {**body.model_dump(exclude={"parts"}), "joined": date(2000, 1, 1), "left": None, "dob": None, "uan": "x", "esi_no": "x", "account": "x", "ifsc": "x",
         "salaries": [{"from": date(2000, 1, 1), "parts": [p.model_dump() for p in body.parts]}]}
    whole = g.wages([(p.kind, g.rupee(p.amount)) for p in body.parts])["total"]
    r = g.pay(e, {}, today, company=sv.settings(ctx.db, c), rules=sv.firm_rules(ctx.db, c.firm_id), heads={}, incomes={k: whole for k in g.fin_year(today)})
    return {**{k: r[k] for k in ("gross", "left_out", "added_back", "wages", "pf", "esi", "pt", "net", "esi_co")}, "points": [p["text"] for p in r["points"]]}


@router.get("/employees-template.xlsx")
def people_template(ctx: Ctx = Depends(current_ctx)):
    return _file(sheets.people_template(), "Employees.xlsx")


@router.post("/clients/{cid}/employees-upload")
async def upload_people(cid: int, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    """Adds new employee numbers and updates known ones. An empty cell leaves what is there. All rows, or none."""
    c = _client(ctx, cid, "prepare")
    try:
        rows, bad = sheets.read_people(await _upload(file))
    except sheets.Unreadable as exc:
        raise HTTPException(400, str(exc)) from exc
    have = {e.code.lower(): e for e in ctx.db.scalars(select(PayEmployee).where(PayEmployee.client_id == c.id))}
    company = sv.settings(ctx.db, c)
    added = changed = 0
    if not rows and not bad:
        bad = ["The sheet has no employees"]
    for r in rows if not bad else []:
        old = have.get(r["code"].lower())
        base = EmployeeIn.model_construct(**{k: f.default for k, f in EmployeeIn.model_fields.items() if not f.is_required()}).model_dump() if old is None else sv.person(old)
        base = {k: v for k, v in base.items() if k in EmployeeIn.model_fields}
        new = {**base, **{k: v for k, v in r.items() if k in EmployeeIn.model_fields and v not in (None, "")}}
        new["state"] = new.get("state") or company["state"]
        if not new.get("joined"):
            bad.append(f"{r['code']}: Joined on is needed for a new employee")
            continue
        if any(len(str(new.get(k) or "")) > n for k, n in (("designation", 80), ("email", 254), ("mobile", 20), ("father", 120), ("address", 300))):
            bad.append(f"{r['code']}: Designation, Email, Mobile, Father's or husband's name or Address is too long")
            continue
        e = old or PayEmployee(firm_id=c.firm_id, client_id=c.id)
        try:
            _fill(e, new)
        except HTTPException as exc:
            bad.append(f"{r['code']}: {exc.detail}")
            continue
        if r["parts"]:
            starts = r.get("starts") or (None if old else new["joined"])
            if starts is None:
                bad.append(f"{r['code']}: Salary from is needed to change the salary")
                continue
            s = next((x for x in e.salaries if x.starts == starts), None)
            if s:
                s.parts = r["parts"]
            else:
                e.salaries.append(PaySalary(firm_id=c.firm_id, client_id=c.id, starts=starts, parts=r["parts"]))
        if old is None:
            ctx.db.add(e)
            added += 1
        else:
            changed += 1
    if bad:
        ctx.db.rollback()
        raise HTTPException(400, "Nothing was saved. " + " · ".join(bad[:15]) + (f" · and {len(bad) - 15} more" if len(bad) > 15 else ""))
    _save(ctx, "Someone else added one of these employees just now. Upload again.")
    _log(ctx, "employees_upload", c, "client", c.id, added=added, changed=changed)
    return {"added": added, "changed": changed}


# ---- a month ----------------------------------------------------------------------------------------------------------------
@router.get("/clients/{cid}/months/{month}")
def see_month(cid: int, month: str, ctx: Ctx = Depends(current_ctx)):
    c, when = _client(ctx, cid), sv.month_of(month)
    m = sv.month_row(ctx.db, c, when)
    rows = sv.work_out(ctx.db, c, when, m)
    hide = {"pan", "uan", "esi_no", "account", "ifsc", "address", "home_address"}
    for r in rows:
        r["person"] = {k: v for k, v in r["person"].items() if k not in hide}
    ok = m is not None and m.status == "approved"
    who = ctx.db.get(User, m.approved_by) if ok and m.approved_by else None
    return {"id": m.id if m else None, "month": month, "status": m.status if m else "open", "rows": rows, "totals": m.totals if ok else g.totals(rows), "points": [] if ok else sv.points(rows),
            "approved_by": who.name if who else None, "approved_at": m.approved_at if ok else None, "dues": sv.dues(m, sv.firm_rules(ctx.db, c.firm_id)) if ok else [],
            "entry_posted": bool(ok and entry.posted(ctx.db, m)), "company": (m.company if ok else sv.settings(ctx.db, c))["name"]}


class GivenIn(BaseModel):
    employee_id: int
    off: float = Field(0, ge=0, le=31, allow_inf_nan=False)
    overtime: float = Field(0, ge=0, le=100_000_000, allow_inf_nan=False)
    bonus: float = Field(0, ge=0, le=100_000_000, allow_inf_nan=False)
    arrears: float = Field(0, ge=0, le=100_000_000, allow_inf_nan=False)
    loan: float = Field(0, ge=0, le=100_000_000, allow_inf_nan=False)
    tds: float = Field(0, ge=0, le=100_000_000, allow_inf_nan=False)


class GivensIn(BaseModel):
    rows: list[GivenIn] = Field(max_length=5000)


def _open_month(ctx: Ctx, c: Client, when: date) -> PayMonth:
    m = sv.month_row(ctx.db, c, when, make=True, lock=True)
    if m.status == "approved":
        raise HTTPException(409, "This month is approved and locked. A firm admin can open it again.")
    return m


def _put(ctx: Ctx, c: Client, m: PayMonth, new: dict[int, dict]) -> None:
    lines = {x.employee_id: x for x in ctx.db.scalars(select(PayLine).where(PayLine.month_id == m.id))}
    on = {e.id for e in sv.on_rolls(ctx.db, c.id, m.month)}
    for eid, v in new.items():
        if eid not in on:
            raise HTTPException(409, "An employee is not on the rolls this month any more. Open the page again.")
        x = lines.get(eid)
        if x is None:
            ctx.db.add(PayLine(firm_id=c.firm_id, client_id=c.id, month_id=m.id, employee_id=eid, given=v))
        else:
            x.given = {**(x.given or {}), **v}
    m.status = "calculated"
    ctx.db.flush()


@router.put("/clients/{cid}/months/{month}")
def put_month(cid: int, month: str, body: GivensIn, ctx: Ctx = Depends(current_ctx)):
    c, when = _client(ctx, cid, "prepare"), sv.month_of(month)
    m = _open_month(ctx, c, when)
    _put(ctx, c, m, {r.employee_id: r.model_dump(exclude={"employee_id"}) for r in body.rows})
    _log(ctx, "attendance", c, "pay_month", m.id, month=month, employees=len(body.rows))
    return {"ok": True}


@router.get("/clients/{cid}/months/{month}/template.xlsx")
def month_template(cid: int, month: str, ctx: Ctx = Depends(current_ctx)):
    c, when = _client(ctx, cid), sv.month_of(month)
    return _file(sheets.month_template(sv.work_out(ctx.db, c, when, sv.month_row(ctx.db, c, when))), f"Attendance {month} {c.name}.xlsx")


@router.post("/clients/{cid}/months/{month}/upload")
async def upload_month(cid: int, month: str, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    c, when = _client(ctx, cid, "prepare"), sv.month_of(month)
    data = await _upload(file)
    m = _open_month(ctx, c, when)
    try:
        got, bad = sheets.read_month(data, {e.code.lower(): e.id for e in sv.on_rolls(ctx.db, c.id, when)})
    except sheets.Unreadable as exc:
        raise HTTPException(400, str(exc)) from exc
    bad += [f"{v['off']:g} unpaid days is more than a month" for v in got.values() if v.get("off", 0) > 31]
    if not got and not bad:
        bad = ["The sheet has no employees"]
    if bad:
        raise HTTPException(400, "Nothing was saved. " + " · ".join(bad[:15]) + (f" · and {len(bad) - 15} more" if len(bad) > 15 else ""))
    _put(ctx, c, m, got)
    _log(ctx, "attendance_upload", c, "pay_month", m.id, month=month, employees=len(got))
    return {"employees": len(got)}


class ApproveIn(BaseModel):
    net: int  # the pay the person saw on the page


@router.post("/clients/{cid}/months/{month}/approve")
def approve(cid: int, month: str, body: ApproveIn, ctx: Ctx = Depends(current_ctx)):
    c, when = _client(ctx, cid, "approve"), sv.month_of(month)
    m = _open_month(ctx, c, when)
    sv.approve(ctx.db, c, m, ctx.user.id, body.net, datetime.now(timezone.utc))
    _log(ctx, "approve", c, "pay_month", m.id, month=month)
    return {"id": m.id}


@router.post("/months/{mid}/reopen")
def reopen(mid: int, ctx: Ctx = Depends(require_firm_admin)):
    m = ctx.db.get(PayMonth, mid)
    if m is None:
        raise HTTPException(404, "Month not found")
    c = _client(ctx, m.client_id, "approve")
    ctx.db.refresh(m, with_for_update=True)
    if m.status != "approved":
        raise HTTPException(409, "This month is already open")
    if entry.posted(ctx.db, m):
        raise HTTPException(409, "The salary entry is already in the books, so this month can't be opened. Put the difference right in the next month, as arrears or a recovery.")
    if ctx.db.scalar(select(PayMonth.id).where(PayMonth.client_id == c.id, PayMonth.status == "approved", PayMonth.month > m.month).limit(1)):
        raise HTTPException(409, "A later month is approved. Open that one first.")
    before = sorted(m.done or {})
    m.status, m.totals, m.company, m.approved_by, m.approved_at, m.done = "calculated", None, None, None, None, {}
    for x in ctx.db.scalars(select(PayLine).where(PayLine.month_id == m.id)):
        x.result = x.person = None
    leave.loosen(ctx.db, c, m.month)
    _log(ctx, "reopen", c, "pay_month", m.id, month=f"{m.month:%Y-%m}", was_done=before)
    return {"ok": True}


# ---- after approval -----------------------------------------------------------------------------------------------------------
def _approved(ctx: Ctx, mid: int, action: str = "view") -> tuple[PayMonth, Client]:
    m = ctx.db.get(PayMonth, mid)
    if m is None:
        raise HTTPException(404, "Month not found")
    c = _client(ctx, m.client_id, action)
    if m.status != "approved":
        raise HTTPException(409, "Approve the month first")
    return m, c


class DoneIn(BaseModel):
    key: str
    done: bool


@router.post("/months/{mid}/done")
def mark_done(mid: int, body: DoneIn, ctx: Ctx = Depends(current_ctx)):
    m, c = _approved(ctx, mid, "prepare")
    ctx.db.refresh(m, with_for_update=True)
    if body.key not in {d["key"] for d in sv.dues(m, sv.firm_rules(ctx.db, c.firm_id))}:
        raise HTTPException(404, "Not found")
    d = {k: v for k, v in (m.done or {}).items() if k != body.key}
    if body.done:
        d[body.key] = {"at": datetime.now(timezone.utc).isoformat(), "by": ctx.user.name}
    m.done = d
    _log(ctx, "done" if body.done else "not_done", c, "pay_month", m.id, month=f"{m.month:%Y-%m}", what=body.key)
    return {"ok": True}


def _own_slip(ctx: Ctx, c: Client) -> dict | None:
    """The company's own payslip format, when it is in use."""
    s = ctx.db.scalar(select(PaySettings).where(PaySettings.client_id == c.id))
    t = ((((s.data if s else None) or {}).get("letters") or {}).get("templates") or {}).get("payslip")
    return t if t and t["on"] else None


def _payslips(t: dict, company: dict, month: date, rows: list[dict], pic: bytes | None) -> list[tuple[str, bytes]]:
    """(name, Word file) for each employee, and first one file with all of them where the format allows it."""
    used = set(t["meaning"].values())
    if lost := slip.left_out(used, rows):
        what = "; ".join(f"{n} ({', '.join(who[:5])}{' and others' if len(who) > 5 else ''})" for n, who in lost.items())
        raise HTTPException(409, f"Your payslip format has no place for: {what}. So its lines would not add up to the total. Add {{Other earnings}} or {{Other deductions}} to the Word file "
                                 "and upload it again under Letters, Payslip format, or go back to the standard payslip there.")
    data = files.load(t["storage_key"])
    got = [slip.values(used, company, month, r) for r in rows]
    out = [(re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", f"Payslip {r['person']['code']} {r['person']['name']} {month:%b %Y}.docx"), template.fill(data, t["meaning"], v, pay, pic)) for r, (v, pay) in zip(rows, got)]
    if len(rows) > 1 and (whole := template.fill_all(data, t["meaning"], got, pic)):
        out.insert(0, (f"All payslips {month:%b %Y}.docx", whole))
    return out


@router.get("/months/{mid}/file/{key}")
def month_file(mid: int, key: str, ctx: Ctx = Depends(current_ctx)):
    m, c = _approved(ctx, mid)
    rows = sv.work_out(ctx.db, c, m.month, m)
    tag = f"{c.name} {m.month:%b %Y}"
    if key in ("pf", "esi") and (lack := sheets.lacking(rows, key)):
        raise HTTPException(409, f"{'UAN' if key == 'pf' else 'ESI number'} is missing for {', '.join(lack[:10])}{' and others' if len(lack) > 10 else ''}. "
                                 "Add it under Employees, press Use the new numbers, then download again.")
    if key == "bank":
        made = _file(sheets.bank(rows, m.month), f"Bank {tag}.xlsx")
    elif key == "pf":
        made = _file(sheets.ecr(rows), f"PF ECR {tag}.txt", "text/plain")
    elif key == "esi":
        made = _file(sheets.esi(rows, m.month), f"ESI {tag}.xlsx")
    elif key.startswith(("pt:", "lwf:")) and key.split(":", 1)[1] in R.STATES:
        kind, state = key.split(":", 1)
        made = _file(sheets.state_list(rows, state, kind), f"{'Professional tax' if kind == 'pt' else 'Welfare fund'} {state} {tag}.xlsx")
    elif key == "register":
        org = ctx.db.get(Org, sv.settings(ctx.db, c)["org_id"] or 0)
        _, names, _ = entry.ledgers(ctx.db, org, sv.settings(ctx.db, c)["ledgers"])
        made = _file(sheets.register(m.company["name"], m.month, rows, m.totals, entry.lines(m.totals, names)), f"Salary register {tag}.xlsx")
    elif key == "payslips" and rows and (own := _own_slip(ctx, c)):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in _payslips(own, m.company, m.month, rows, logo.of(c)):
                z.writestr(name, data)
        made = _file(b.getvalue(), f"Payslips {tag}.zip", "application/zip")
    elif key == "payslips":
        made = _file(payslip.make(m.company, m.month, rows, logo.of(c)), f"Payslips {tag}.pdf", "application/pdf")
    elif key.startswith("payslip-") and key[8:].isdigit():
        one = [r for r in rows if r["employee_id"] == int(key[8:])]
        if not one:
            raise HTTPException(404, "Payslip not found")
        if own := _own_slip(ctx, c):
            name, data = _payslips(own, m.company, m.month, one, logo.of(c))[0]
            made = _file(data, name, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        else:
            made = _file(payslip.make(m.company, m.month, one, logo.of(c)), f"Payslip {one[0]['person']['name']} {m.month:%b %Y}.pdf", "application/pdf")
    else:
        raise HTTPException(404, "File not found")
    _log(ctx, "download", c, "pay_month", m.id, month=f"{m.month:%Y-%m}", what=key)
    return made


@router.post("/months/{mid}/refresh-numbers")
def refresh_numbers(mid: int, ctx: Ctx = Depends(current_ctx)):
    """Takes UAN, ESI number, PAN and bank details added after approval. No amount changes."""
    m, c = _approved(ctx, mid, "prepare")
    n = 0
    for x in ctx.db.scalars(select(PayLine).where(PayLine.month_id == m.id, PayLine.person.is_not(None))):
        old, e = json.loads(decrypt(x.person)), ctx.db.get(PayEmployee, x.employee_id)
        new = {**old, **{k: v for k, v in sv.secrets(e).items() if v}}
        if new != old:
            x.person = encrypt(json.dumps(new))
            n += 1
    _log(ctx, "refresh_numbers", c, "pay_month", m.id, month=f"{m.month:%Y-%m}", employees=n)
    return {"changed": n}


# ---- the salary entry ------------------------------------------------------------------------------------------------------------
def _books(ctx: Ctx, c: Client) -> tuple[Org | None, str | None, dict]:
    s = sv.settings(ctx.db, c)
    o = ctx.db.get(Org, s["org_id"]) if s["org_id"] else None
    kind = None
    if o is not None:
        kind = "tally" if o.provider == "tally" else "zoho" if ctx.db.scalar(select(ZohoConnection.id).where(ZohoConnection.org_id == o.id)) else None
    return o, kind, s["ledgers"]


@router.get("/months/{mid}/entry")
def see_entry(mid: int, ctx: Ctx = Depends(current_ctx)):
    m, c = _approved(ctx, mid)
    o, kind, chosen = _books(ctx, c)
    names, got, _ = entry.ledgers(ctx.db, o, chosen)
    a = entry.amounts(m.totals)
    return {"books": kind, "org_id": o.id if o else None, "company": o.name if o else None, "names": names,
            "lines": [{"role": r, "what": entry.ROLES[r][0], "side": entry.ROLES[r][1], "amount": a[r], "ledger": got[r], "guessed": bool(got[r]) and chosen.get(r) != got[r]} for r in entry.ROLES if a[r]]}


class LedgersIn(BaseModel):
    ledgers: dict[str, str | None]


@router.put("/months/{mid}/ledgers")
def put_ledgers(mid: int, body: LedgersIn, ctx: Ctx = Depends(current_ctx)):
    m, c = _approved(ctx, mid, "prepare")
    o, _, chosen = _books(ctx, c)
    names, _, _ = entry.ledgers(ctx.db, o, chosen)
    if any(r not in entry.ROLES or (n and n not in names) for r, n in body.ledgers.items()):
        raise HTTPException(400, "Choose a ledger from the list")
    _keep(ctx, c, {"ledgers": {**chosen, **{r: n for r, n in body.ledgers.items() if n}}})
    _log(ctx, "ledgers", c, "client", c.id)
    return {"ok": True}


def _tally(ctx: Ctx, mid: int, action: str):
    m, c = _approved(ctx, mid, action)
    o, kind, chosen = _books(ctx, c)
    if kind != "tally":
        raise HTTPException(409, "This company's books are not kept in Tally.")
    return m, c, o, entry.tally_item(ctx.db, o, m, chosen)


@router.get("/months/{mid}/tally-preview")
def tally_preview(mid: int, ctx: Ctx = Depends(current_ctx)):
    from app.api.tally import _eco_waiting, _open_on, _post_ok
    from app.tally import service

    _, _, o, it = _tally(ctx, mid, "view")
    k = service.connector_for(ctx.db, o)
    cs = (k.status or {}) if k else {}
    return {"company": o.tally_company, "connector": k.name if k else None, "online": bool(k and service.online(k)), "tally_ok": bool(cs.get("tally_ok")), "writes": cs.get("writes"),
            "connector_version": cs.get("version"), "copies": len(cs.get("copies") or {}), "company_open": bool(service.holder(ctx.db, o)), "open_on": _open_on(ctx.db, o), "post_ok": _post_ok(ctx.db, o),
            "queued": service.waiting(ctx.db, o.id), "items": [{**it.out(), "waiting": _eco_waiting(ctx.db, o.id).get(it.id)}], "ready": int(not it.problem and not it.done), "posted": int(bool(it.done))}


class TallyIn(BaseModel):
    ids: list[str]
    company: str = ""


@router.post("/months/{mid}/tally-post")
def tally_post(mid: int, body: TallyIn, ctx: Ctx = Depends(current_ctx)):
    from app.tally import service

    m, c, o, it = _tally(ctx, mid, "post")
    if body.company != o.tally_company:
        raise HTTPException(409, "The Tally company has changed since the preview. Open the preview again.")
    k = service.connector_for(ctx.db, o)
    if not k:
        raise HTTPException(409, "No Tally connector is set up yet. A firm admin adds one under Connect › Tally.")
    if (k.status or {}).get("writes") is False and service.holder(ctx.db, o) is k:
        raise HTTPException(409, service.REFUSED_HELP)
    res = service.start_eco_posts(ctx.db, o, k, [it] if it.id in body.ids else [], ctx.user.id)
    _log(ctx, "tally_post", c, "pay_month", m.id, month=f"{m.month:%Y-%m}", company=o.tally_company)
    return {"results": res, "queued": sum(r["result"] == "queued" for r in res)}


@router.get("/months/{mid}/tally-xml")
def tally_xml(mid: int, ctx: Ctx = Depends(current_ctx)):
    from app.tally import eco_post as ep
    from app.tally import post as tp

    m, c, o, it = _tally(ctx, mid, "prepare")
    if it.problem or it.done:
        raise HTTPException(409, it.problem or "The salary entry is already in the books")
    _log(ctx, "tally_xml", c, "pay_month", m.id, month=f"{m.month:%Y-%m}")
    return _file(tp.import_xml(o.tally_company, [ep.voucher_xml(o.firm_id, it)]).encode(), f"tally-salary-{m.month:%Y-%m}.xml", "application/xml")


@router.post("/months/{mid}/tally-imported")
def tally_imported(mid: int, body: TallyIn, ctx: Ctx = Depends(current_ctx)):
    m, c, o, it = _tally(ctx, mid, "post")
    if it.problem or it.done or it.id not in body.ids:
        raise HTTPException(409, it.problem or "The salary entry is already in the books")
    ctx.db.add(ZohoPost(firm_id=o.firm_id, client_id=o.client_id, org_id=o.id, entity_type=it.entity_type, entity_id=it.entity_id, action=it.log_action, status="posted", posted_by=ctx.user.id,
                        zoho_id=it.remote_id(o.firm_id)[:60], request={"how": "file", "remote_id": it.remote_id(o.firm_id), "company": o.tally_company}))
    _save(ctx, "The salary entry is already in the books")
    _log(ctx, "tally_imported", c, "pay_month", m.id, month=f"{m.month:%Y-%m}")
    return {"marked": 1}


def _zoho(ctx: Ctx, mid: int, action: str):
    m, c = _approved(ctx, mid, action)
    o, kind, chosen = _books(ctx, c)
    if kind != "zoho":
        raise HTTPException(409, "This company is not connected to Zoho Books.")
    return m, c, o, entry.zoho_item(ctx.db, o, m, chosen)


@router.get("/months/{mid}/zoho-preview")
def zoho_preview(mid: int, ctx: Ctx = Depends(current_ctx)):
    _, _, _, it = _zoho(ctx, mid, "view")
    return {"items": [it.out()], "ready": int(not it.problem and not it.done), "posted": int(bool(it.done))}


class RefsIn(BaseModel):
    refs: list[str]


@router.post("/months/{mid}/zoho-post")
def zoho_post(mid: int, body: RefsIn, ctx: Ctx = Depends(current_ctx)):
    from app.api.sales import _scope_check, _zerr
    from app.zoho import client as zc
    from app.zoho import post as zp
    from app.zoho.connection import client_for

    m, c, o, it = _zoho(ctx, mid, "post")
    _scope_check(ctx, o.id, "create journals", "journals for salary")
    try:
        z = client_for(ctx.db, o.id)
    except (zc.ZohoError, httpx.HTTPError) as e:
        raise _zerr(e) from e
    _log(ctx, "zoho_post", c, "pay_month", m.id, month=f"{m.month:%Y-%m}")
    res = zp.execute(ctx.db, z, [it] if it.ref in body.refs else [], user=ctx.user, client_id=c.id, org_id=o.id, firm_id=o.firm_id, platform=ctx.is_platform_admin, on_posted=lambda i, zid: None)
    return {"results": res}


# ---- rules by state -----------------------------------------------------------------------------------------------------------------
@router.get("/rules")
def rules(ctx: Ctx = Depends(current_ctx)):
    if not ctx.is_firm_admin and not visible_client_ids(ctx, "payroll"):
        raise HTTPException(403, "You do not have the Payroll permission")
    every = sv.firm_rules(ctx.db, ctx.firm_id)
    rows = [{**r, "in_use": r is R.pick(every, r["kind"], r["state"], date.today())} for r in every]
    return {"rules": rows, "states": R.STATES, "india": {"pf_limits": [{"from": d, "limit": n} for d, n in R.PF_LIMIT], "pf": R.PF, "esi": R.ESI}}


class SlabIn(BaseModel):
    from_: float = Field(alias="from", ge=0, le=1e9, allow_inf_nan=False)
    tax: int = Field(ge=0, le=2500)
    feb: int | None = Field(None, ge=0, le=2500)


class PtIn(BaseModel):
    basis: Literal["month", "half_year", "year"] = "month"
    slabs: list[SlabIn] = Field(max_length=20)
    women: list[SlabIn] | None = Field(None, max_length=20)
    due_day: int | None = Field(None, ge=1, le=28)
    months: list[int] | None = None


class LwfIn(BaseModel):
    employee: int = Field(ge=0, le=10000)
    employer: int = Field(ge=0, le=10000)
    months: list[int] = Field(min_length=1, max_length=12)
    min_employees: int = Field(0, ge=0, le=1000)
    due_day: int | None = Field(None, ge=1, le=28)


class MinRowIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    amount: float = Field(gt=0, le=1e7, allow_inf_nan=False)


class MinIn(BaseModel):
    rows: list[MinRowIn] = Field(min_length=1, max_length=300)


class RuleIn(BaseModel):
    kind: Literal["pt", "lwf", "minwage"]
    state: str
    starts: date | None = None
    data: dict
    confirmed: bool = False
    source: str = Field("", max_length=500)
    note: str = Field("", max_length=300)


@router.put("/rules")
def put_rule(body: RuleIn, ctx: Ctx = Depends(require_firm_admin)):
    """Saves the rule of a kind and state from its start date. Months already approved keep what they had."""
    if body.state not in R.STATES:
        raise HTTPException(400, "Choose the state")
    if body.source and not re.match(r"https?://", body.source):
        raise HTTPException(400, "The source should be a web link that starts with https://")
    try:
        d = {"pt": PtIn, "lwf": LwfIn, "minwage": MinIn}[body.kind].model_validate(body.data).model_dump(by_alias=True)
    except ValueError as exc:
        raise HTTPException(400, "Fill in every amount as a number") from exc
    if any(not 1 <= x <= 12 for x in d.get("months") or []):
        raise HTTPException(400, "Choose the months from the list")
    if d.get("basis") == "half_year" and sorted(4 <= x <= 9 for x in d["months"] or []) != [False, True]:
        raise HTTPException(400, "Choose one month of each half-year")
    same = select(PayRule).where(PayRule.firm_id == ctx.firm_id, PayRule.kind == body.kind, PayRule.state == body.state)
    r = ctx.db.scalar(same.where(PayRule.starts.is_(None) if body.starts is None else PayRule.starts == body.starts))
    before = {"data": r.data, "confirmed": r.confirmed} if r else None
    if r is None:
        r = PayRule(firm_id=ctx.firm_id, kind=body.kind, state=body.state, starts=body.starts)
        ctx.db.add(r)
    r.data, r.confirmed, r.source, r.note, r.updated_by, r.updated_at = d, body.confirmed, body.source or None, body.note or None, ctx.user.id, datetime.now(timezone.utc)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "payroll.rule", "pay_rule", r.id, before=before, after={"kind": r.kind, "state": r.state, "starts": r.starts, "data": d, "confirmed": r.confirmed})
    return {"id": r.id}


@router.delete("/rules/{rid}")
def drop_rule(rid: int, ctx: Ctx = Depends(require_firm_admin)):
    r = ctx.db.get(PayRule, rid)
    if r is None or r.firm_id != ctx.firm_id:
        raise HTTPException(404, "Rule not found")
    audit(ctx.db, ctx.user, "payroll.rule_delete", "pay_rule", r.id, before={"kind": r.kind, "state": r.state, "starts": r.starts, "data": r.data})
    ctx.db.delete(r)
    return {"ok": True}


# ---- who may open payroll ----------------------------------------------------------------------------------------------------------------
LEVELS = {"none": (), "prepare": ("view", "prepare"), "full": ("view", "prepare", "approve", "post")}


class AccessIn(BaseModel):
    client_ids: list[int] = Field(min_length=1, max_length=2000)
    level: Literal["none", "prepare", "full"]


@router.put("/access/{uid}")
def set_access(uid: int, body: AccessIn, ctx: Ctx = Depends(require_firm_admin)):
    """The Payroll permission of one person, given on its own. It goes only to companies the person can already open."""
    u = ctx.db.get(User, uid)
    if u is None or u.firm_id != ctx.firm_id or u.role != "member":
        raise HTTPException(404, "User not found")
    ids = set(ctx.db.scalars(select(Client.id).where(Client.firm_id == ctx.firm_id, Client.id.in_(body.client_ids))))
    if ids != set(body.client_ids):
        raise HTTPException(404, "Client not found")
    opens = set(ctx.db.scalars(select(Grant.client_id).where(Grant.user_id == uid, Grant.module != "payroll", Grant.action == "view")))
    if body.level != "none" and ids - opens:
        raise HTTPException(409, f"First give {u.name} access to the company. Payroll is added on top of that.")
    for cid in ids:
        ctx.db.execute(delete(Grant).where(Grant.user_id == uid, Grant.client_id == cid, Grant.module == "payroll"))
        ctx.db.add_all(Grant(firm_id=ctx.firm_id, user_id=uid, client_id=cid, module="payroll", action=a) for a in LEVELS[body.level])
        audit(ctx.db, ctx.user, "payroll.access", "user", uid, client_id=cid, after={"level": body.level})
    return {"ok": True}
