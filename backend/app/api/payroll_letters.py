"""Payroll > Letters: offers, appointments and promotions. Same rule as the rest of Payroll: only its own permission opens them."""

import json
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.payroll import PartIn, TryIn, _client, _file, _keep, _log, _parts, _save, try_salary
from app.core.crypto import decrypt, encrypt
from app.core.deps import Ctx, current_ctx
from app.drafting import doc
from app.models import Client, PayEmployee, PayLetter, PayMonth, PaySalary, PaySettings
from app.payroll import letters as L
from app.payroll import rules as R
from app.payroll import service as sv
from app.portal import files

router = APIRouter(prefix="/api/payroll", tags=["payroll"])
WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
GIVEN = ("given", "accepted", "declined")


def _words(ctx: Ctx, c: Client) -> dict:
    s = ctx.db.scalar(select(PaySettings).where(PaySettings.client_id == c.id))
    return L.wording(((s.data if s else None) or {}).get("letters"))


def _letter(ctx: Ctx, lid: int, action: str = "view", lock: bool = False) -> tuple[PayLetter, Client]:
    x = ctx.db.get(PayLetter, lid)
    if x is None:
        raise HTTPException(404, "Letter not found")
    c = _client(ctx, x.client_id, action)
    if lock:  # two people pressing at the same moment: the second one sees what the first one did
        ctx.db.refresh(x, with_for_update=True)
    return x, c


def _draft(x: PayLetter) -> None:
    if x.status != "draft":
        raise HTTPException(409, "This letter is already given, so its words can't change")


def _ref(x: PayLetter, w: dict) -> str:
    if x.data.get("ref"):  # as it was when given
        return x.data["ref"]
    return f"{w['head'].get('prefix') or 'HR'}/{x.number:03}" if x.number else ""


def _who(ctx: Ctx, c: Client, x: PayLetter) -> dict:
    e = ctx.db.get(PayEmployee, x.employee_id) if x.employee_id and x.kind != "offer" else None
    if e is None:
        return {}
    p = sv.person(e)
    on = _date(x.data.get("from")) if x.kind == "promotion" else max(e.joined, date.today())
    s = [k for k in e.salaries if (k.starts < on if x.kind == "promotion" else k.starts <= on)] if on else list(e.salaries)
    s = s[-1:] or list(e.salaries[:1])
    parts = s[0].parts if s else []
    company = sv.settings(ctx.db, c)
    esi = False
    if parts:
        t = try_salary(c.id, TryIn(parts=[PartIn(**k) for k in parts], state=e.state, **{k: p[k] for k in ("pf", "pf_on_full", "pension", "esi", "disability", "pt_exempt", "gender") if k in p}), ctx)
        esi = t["esi"] > 0 or t["esi_co"] > 0
    return {**{k: p.get(k) for k in ("name", "code", "designation", "dob", "joined", "uan", "esi_no", "state")}, "parts": parts, "pf": bool(company["pf_on"] and p.get("pf", True)), "esi": esi}


def _date(v) -> date | None:
    try:
        return date.fromisoformat(v) if v else None
    except (TypeError, ValueError):
        return None


def _make(ctx: Ctx, c: Client, x: PayLetter, data: dict | None = None) -> dict:
    if x.content:
        k = json.loads(decrypt(x.content))
        return {**k, "blocks": [doc.Block(**b) for b in k["blocks"]], "missing": []}
    w = _words(ctx, c)
    if data is not None:
        x = PayLetter(kind=x.kind, employee_id=x.employee_id, number=x.number, data=data)
    return L.build(x.kind, x.data, _who(ctx, c, x), sv.settings(ctx.db, c), w, _ref(x, w))


def _shown(m: dict) -> dict:
    return {"html": doc.html_of(m["blocks"]), "lead": m["lead"], "missing": m["missing"]}


def _row(x: PayLetter, w: dict, post: str | None = None) -> dict:
    return {"id": x.id, "kind": x.kind, "ref": _ref(x, w), "name": x.name, "post": x.data.get("new_designation") or x.data.get("designation") or post or "", "date": x.data.get("date"), "status": x.status,
            "employee_id": x.employee_id, "signed": x.filename}


# ---- the list -------------------------------------------------------------------------------------------------------------
@router.get("/clients/{cid}/letters")
def letters(cid: int, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid)
    w = _words(ctx, c)
    people = {e.id: e for e in ctx.db.scalars(select(PayEmployee).where(PayEmployee.client_id == c.id).order_by(PayEmployee.code))}
    rows = list(ctx.db.scalars(select(PayLetter).where(PayLetter.client_id == c.id).order_by(PayLetter.id.desc())))
    have = {x.employee_id for x in rows if x.kind == "appointment" and x.status != "draft"}
    post = lambda e: (e.data or {}).get("designation") if e else None  # noqa: E731
    out = []
    for x in rows:
        r = _row(x, w, post(people.get(x.employee_id)))
        r["missing"] = len(_make(ctx, c, x)["missing"]) if x.status == "draft" else 0
        out.append(r)
    here = [e for e in people.values() if not e.left or e.left >= date.today()]
    return {"letters": out, "people": [{"id": e.id, "code": e.code, "name": e.name} for e in here],
            "lacking": [{"id": e.id, "code": e.code, "name": e.name} for e in here if e.id not in have]}


class NewIn(BaseModel):
    kind: Literal["offer", "appointment", "promotion"]
    employee_id: int | None = None


@router.post("/clients/{cid}/letters")
def new_letter(cid: int, body: NewIn, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare")
    e = None
    if body.kind != "offer":
        e = ctx.db.get(PayEmployee, body.employee_id) if body.employee_id else None
        if e is None or e.client_id != c.id:
            raise HTTPException(400, "Choose the employee")
        same = ctx.db.scalar(select(PayLetter).where(PayLetter.employee_id == e.id, PayLetter.kind == body.kind, PayLetter.status == "draft"))
        if same:
            return {"id": same.id}
    before: dict = {}
    if e:
        for x in ctx.db.scalars(select(PayLetter).where(PayLetter.employee_id == e.id, PayLetter.status != "paper").order_by(PayLetter.id)):
            before |= x.data | ({"offer_date": x.data.get("date")} if x.kind == "offer" else {"appointed_on": x.data.get("date")} if x.kind == "appointment" else {})
    data = L.fresh(body.kind, date.today(), before)
    if body.kind == "promotion":
        now = [s for s in e.salaries if s.starts <= date.today()] or e.salaries[:1]
        data["parts"] = [dict(p) for p in now[-1].parts] if now else []
        data["change_pay"] = True
    n = (ctx.db.scalar(select(func.max(PayLetter.number)).where(PayLetter.client_id == c.id)) or 0) + 1
    x = PayLetter(firm_id=c.firm_id, client_id=c.id, employee_id=e.id if e else None, kind=body.kind, number=n, name=e.name if e else "", data=data, created_by=ctx.user.id)
    ctx.db.add(x)
    _save(ctx, "Someone else made a letter just now. Press again.")
    _log(ctx, "letter_new", c, "pay_letter", x.id, letter=x.kind)
    return {"id": x.id}


class PaperIn(BaseModel):
    employee_ids: list[int] = Field(min_length=1, max_length=2000)


@router.post("/clients/{cid}/letters/on-paper")
def on_paper(cid: int, body: PaperIn, ctx: Ctx = Depends(current_ctx)):
    """These people already have a letter of appointment, given outside the app."""
    c = _client(ctx, cid, "prepare")
    people = list(ctx.db.scalars(select(PayEmployee).where(PayEmployee.client_id == c.id, PayEmployee.id.in_(body.employee_ids))))
    have = set(ctx.db.scalars(select(PayLetter.employee_id).where(PayLetter.client_id == c.id, PayLetter.kind == "appointment", PayLetter.status != "draft")))
    for e in people:
        if e.id not in have:
            ctx.db.add(PayLetter(firm_id=c.firm_id, client_id=c.id, employee_id=e.id, kind="appointment", status="paper", name=e.name, data={}, created_by=ctx.user.id))
    _log(ctx, "letter_on_paper", c, "client", c.id, employees=len({e.id for e in people} - have))
    return {"ok": True}


# ---- the wording ------------------------------------------------------------------------------------------------------------
class TermIn(BaseModel):
    key: str = Field(min_length=1, max_length=40)
    title: str = Field("", max_length=80)
    text: str = Field(max_length=3000)


class WordsIn(BaseModel):
    opening: str = Field(max_length=3000)
    closing: str = Field(max_length=3000)
    terms: list[TermIn] = Field(max_length=60)


@router.get("/clients/{cid}/letters-wording")
def get_wording(cid: int, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid)
    return {**_words(ctx, c), "head_fields": L.HEAD, "words": {k: [{"key": w, "label": L.NAMES[w]} for w in ws] for k, ws in L.WORDS.items()}}


def _put_words(ctx: Ctx, c: Client, key: str, value: dict | None) -> None:
    s = ctx.db.scalar(select(PaySettings).where(PaySettings.client_id == c.id).with_for_update())
    own = {k: v for k, v in (((s.data if s else None) or {}).get("letters") or {}).items() if k != key}
    _keep(ctx, c, {"letters": own | ({key: value} if value is not None else {})})
    _log(ctx, "letter_wording", c, "client", c.id, letter=key, standard=value is None)


class HeadIn(BaseModel):
    contact: str = Field("", max_length=300)
    prefix: str = Field("HR", max_length=30, pattern=r"^[A-Za-z0-9/ ._-]*$")
    lin: str = Field("", max_length=40)
    signatory: str = Field("", max_length=120)
    signatory_post: str = Field("", max_length=120)
    hours: str = Field("", max_length=200)
    weekly_off: str = Field("", max_length=60)
    pay_day: str = Field("", max_length=40)
    retire: str = Field("", max_length=10)
    city: str = Field("", max_length=80)
    printed: bool = False


@router.put("/clients/{cid}/letters-wording/head")
def put_head(cid: int, body: HeadIn, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare")
    _put_words(ctx, c, "head", {k: v.strip() if isinstance(v, str) else v for k, v in body.model_dump().items()})
    return {"ok": True}


@router.put("/clients/{cid}/letters-wording/{kind}")
def put_wording(cid: int, kind: Literal["offer", "appointment", "promotion"], body: WordsIn, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare")
    v = body.model_dump()
    bad = L.wording_problems(kind, v)
    if len({t["key"] for t in v["terms"]}) < len(v["terms"]):
        bad.append("Two terms are the same")
    if bad:
        raise HTTPException(400, " · ".join(bad))
    _put_words(ctx, c, kind, v)
    return {"ok": True}


@router.delete("/clients/{cid}/letters-wording/{kind}")
def standard_wording(cid: int, kind: Literal["offer", "appointment", "promotion"], ctx: Ctx = Depends(current_ctx)):
    _put_words(ctx, _client(ctx, cid, "prepare"), kind, None)
    return {"ok": True}


# ---- one letter --------------------------------------------------------------------------------------------------------------
class DataIn(BaseModel):
    text: dict[str, str] = Field(default_factory=dict)
    parts: list[PartIn] = Field(default_factory=list, max_length=20)
    change_pay: bool = True


def _data(x: PayLetter, body: DataIn) -> dict:
    fields = {f["key"]: f for f in L.FIELDS[x.kind]}
    out: dict = {}
    for k, v in body.text.items():
        f = fields.get(k)
        if f is None or f["kind"] == "parts":
            continue
        v = v.strip()
        if len(v) > (3000 if f["kind"] == "long" else 200):
            raise HTTPException(400, f"{f['label']} is too long")
        ok = {"date": lambda: _date(v) is not None, "number": lambda: v.isdigit() and len(v) <= 3, "select": lambda: v in f["options"]}.get(f["kind"], lambda: True)
        if v and not ok():
            raise HTTPException(400, f"{f['label']} is not right")
        out[k] = v
    if "parts" in fields:
        typed = [p for p in body.parts if p.amount]
        out["parts"] = _parts(typed) if typed else []
    if x.kind == "promotion":
        out["change_pay"] = body.change_pay
    return out


@router.get("/letters/{lid}")
def one_letter(lid: int, ctx: Ctx = Depends(current_ctx)):
    x, c = _letter(ctx, lid)
    w = _words(ctx, c)
    who = _who(ctx, c, x) if x.status == "draft" else {}
    return {**_row(x, w, who.get("designation")), "client_id": c.id, "data": x.data, "fields": L.FIELDS[x.kind], "who": who, "changed_pay": x.changed_pay, "given_at": x.given_at,
            **(_shown(_make(ctx, c, x)) if x.status != "paper" else {"html": "", "lead": [], "missing": []})}


@router.post("/letters/{lid}/preview")
def preview(lid: int, body: DataIn, ctx: Ctx = Depends(current_ctx)):
    x, c = _letter(ctx, lid)
    _draft(x)
    return _shown(_make(ctx, c, x, _data(x, body)))


@router.put("/letters/{lid}")
def put_letter(lid: int, body: DataIn, ctx: Ctx = Depends(current_ctx)):
    x, c = _letter(ctx, lid, "prepare", lock=True)
    _draft(x)
    x.data = _data(x, body)
    if x.kind == "offer":
        x.name = x.data.get("name", "")[:120]
    _log(ctx, "letter_change", c, "pay_letter", x.id, letter=x.kind)
    return {"ok": True}


@router.delete("/letters/{lid}")
def drop_letter(lid: int, background: BackgroundTasks, ctx: Ctx = Depends(current_ctx)):
    x, c = _letter(ctx, lid, "prepare", lock=True)
    if x.status not in ("draft", "paper"):
        raise HTTPException(409, "A letter that was given stays on record")
    if x.storage_key:
        background.add_task(files.remove, [x.storage_key])
    _log(ctx, "letter_delete", c, "pay_letter", x.id, letter=x.kind)
    ctx.db.delete(x)
    ctx.db.commit()
    return {"ok": True}


@router.post("/letters/{lid}/given")
def give(lid: int, ctx: Ctx = Depends(current_ctx)):
    """From here on the words stay as they are. A promotion also changes the post and the salary in Payroll, if asked to."""
    x, c = _letter(ctx, lid, "prepare", lock=True)
    _draft(x)
    m = _make(ctx, c, x)
    if m["missing"]:
        raise HTTPException(409, "Still missing: " + ", ".join(m["missing"]))
    say = ""
    if x.kind == "promotion":
        e, starts = ctx.db.get(PayEmployee, x.employee_id), date.fromisoformat(x.data["from"])
        if starts <= e.joined:
            raise HTTPException(409, "The promotion starts on or before the joining day")
        if x.data.get("change_pay"):
            if any(s.starts > starts for s in e.salaries):
                raise HTTPException(409, "Payroll already has a salary from a later date. Remove it under Employees first, or untick the change in Payroll.")
            s = next((s for s in e.salaries if s.starts == starts), None)
            if s:
                s.parts = x.data["parts"]
            else:
                e.salaries.append(PaySalary(firm_id=c.firm_id, client_id=c.id, starts=starts, parts=x.data["parts"]))
            old = (e.data or {}).get("designation") or ""
            e.data = {**(e.data or {}), "designation": x.data["new_designation"][:80], "title_was": {"until": starts.isoformat(), "title": old}}
            x.changed_pay = True
            done = ctx.db.scalar(select(func.max(PayMonth.month)).where(PayMonth.client_id == c.id, PayMonth.status == "approved", PayMonth.month >= starts.replace(day=1)))
            if done:
                say = f"The salary till {done:%B %Y} is already approved, so the higher pay of those days is not in it. Add it as arrears in the next month."
    x.content = encrypt(json.dumps({"blocks": [b.__dict__ for b in m["blocks"]], "lead": m["lead"], "room": m["room"]}))
    x.data = {**x.data, "ref": _ref(x, _words(ctx, c))}
    x.status, x.given_at = "given", datetime.now(timezone.utc)
    _save(ctx, "Someone else changed this employee just now. Open the page again.")
    _log(ctx, "letter_given", c, "pay_letter", x.id, letter=x.kind, changed_payroll=x.changed_pay)
    return {"ok": True, "say": say}


@router.post("/letters/{lid}/reopen")
def reopen_letter(lid: int, ctx: Ctx = Depends(current_ctx)):
    """For one marked as given by mistake."""
    x, c = _letter(ctx, lid, "prepare", lock=True)
    if x.status not in GIVEN:
        raise HTTPException(409, "This letter is not given yet")
    if x.storage_key:
        raise HTTPException(409, "The signed copy is kept, so this letter stays as it is. Make a new letter instead.")
    if x.changed_pay:
        raise HTTPException(409, "This letter already changed the salary in Payroll. Make a new letter instead.")
    if x.kind == "offer" and x.employee_id:
        raise HTTPException(409, "This person is already an employee")
    x.status, x.content, x.given_at = "draft", None, None
    x.data = {k: v for k, v in x.data.items() if k != "ref"}
    _log(ctx, "letter_reopen", c, "pay_letter", x.id, letter=x.kind)
    return {"ok": True}


class AnswerIn(BaseModel):
    accepted: bool


@router.post("/letters/{lid}/answer")
def answer(lid: int, body: AnswerIn, ctx: Ctx = Depends(current_ctx)):
    x, c = _letter(ctx, lid, "prepare", lock=True)
    if x.kind != "offer" or x.status not in GIVEN:
        raise HTTPException(409, "Only an offer that was given has an answer")
    if x.employee_id:
        raise HTTPException(409, "This person is already an employee")
    x.status = "accepted" if body.accepted else "declined"
    _log(ctx, "letter_answer", c, "pay_letter", x.id, answer=x.status)
    return {"ok": True}


class JoinIn(BaseModel):
    code: str = Field(min_length=1, max_length=30)
    state: str


@router.post("/letters/{lid}/employee")
def join(lid: int, body: JoinIn, ctx: Ctx = Depends(current_ctx)):
    """The person of an accepted offer becomes an employee, with the post, joining date and salary of the offer."""
    x, c = _letter(ctx, lid, "prepare", lock=True)
    if x.kind != "offer" or x.status != "accepted":
        raise HTTPException(409, "Mark the offer as accepted first")
    if x.employee_id:
        raise HTTPException(409, "This person is already an employee")
    if body.state not in R.STATES or not body.code.strip():
        raise HTTPException(400, "Type the employee number and choose the state of work")
    d = x.data
    joined = date.fromisoformat(d["joined"])
    e = PayEmployee(firm_id=c.firm_id, client_id=c.id, code=body.code.strip(), name=x.name, state=body.state, joined=joined, data={"designation": d.get("designation", "")[:80]},
                    salaries=[PaySalary(firm_id=c.firm_id, client_id=c.id, starts=joined, parts=d["parts"])])
    ctx.db.add(e)
    _save(ctx, f"Employee number {body.code} is already used")
    x.employee_id = e.id
    _log(ctx, "employee_add", c, "pay_employee", e.id, code=e.code, from_offer=x.id)
    return {"id": e.id}


# ---- files ------------------------------------------------------------------------------------------------------------------
@router.get("/letters/{lid}/file.{ext}")
def letter_file(lid: int, ext: Literal["pdf", "docx"], ctx: Ctx = Depends(current_ctx)):
    x, c = _letter(ctx, lid)
    if x.status == "paper":
        raise HTTPException(404, "This letter was given on paper, outside the app")
    m = _make(ctx, c, x)
    title = f"{L.KINDS[x.kind]} {x.name}"
    _log(ctx, "letter_download", c, "pay_letter", x.id, letter=x.kind, file=ext)
    if ext == "pdf":
        return _file(doc.pdf(m["blocks"], title, m["lead"], m["room"]), f"{title}.pdf", "application/pdf")
    return _file(doc.word(m["blocks"], m["lead"], m["room"]), f"{title}.docx", WORD)


@router.post("/letters/{lid}/signed")
async def add_signed(lid: int, background: BackgroundTasks, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    name, data = await files.read(file)
    x, c = _letter(ctx, lid, "prepare", lock=True)
    if x.status == "draft":
        raise HTTPException(409, "Mark the letter as given first")
    old = x.storage_key
    kept = files.save(c.firm_id, name, data)
    x.filename, x.storage_key = kept["filename"], kept["storage_key"]
    if x.kind == "offer" and x.status == "given":
        x.status = "accepted"
    _log(ctx, "letter_signed", c, "pay_letter", x.id, letter=x.kind)
    ctx.db.commit()
    if old:
        background.add_task(files.remove, [old])
    return {"ok": True}


@router.get("/letters/{lid}/signed")
def get_signed(lid: int, ctx: Ctx = Depends(current_ctx)):
    x, c = _letter(ctx, lid)
    if not x.storage_key:
        raise HTTPException(404, "No signed copy yet")
    out = files.send(x.filename, x.storage_key)
    _log(ctx, "letter_download", c, "pay_letter", x.id, letter=x.kind, file="signed")
    return out
