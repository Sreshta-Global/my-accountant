"""ROC: the company record, its changes, the statutory registers, and what is due at the Registrar. Open to whoever opens the client; only those who approve can confirm."""

import io
import zipfile
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import delete, func, select

from app.api.payroll import _file, _upload
from app.core import logo
from app.core.audit import audit
from app.core.crypto import decrypt, encrypt
from app.core.deps import FILE_MODULES, Ctx, current_ctx, has_permission, require_any, require_firm_admin
from app.models import Client, Grant, RocCompany, RocDone, RocEvent, RocFile, RocMeeting, RocPerson, RocRule, RocWork
from app.payroll.sheets import plain_sheet
from app.portal import files
from app.registration import known
from app.roc import due as du
from app.roc import record as rc
from app.roc import registers as rg
from app.roc import sheet as sh

router = APIRouter(prefix="/api/roc", tags=["roc"])
PDF = "application/pdf"
TYPES = ("private_company", "opc", "llp")
GUESS = {"company": "private_company", "opc": "opc", "llp": "llp"}


# ---- reading ---------------------------------------------------------------------------------------------------------------
def _client(ctx: Ctx, cid: int, action: str = "view", lock: bool = False) -> Client:
    require_any(ctx, cid, action)
    if lock:
        ctx.db.scalar(select(Client.id).where(Client.id == cid).with_for_update())
    return ctx.db.get(Client, cid)


def _company(ctx: Ctx, c: Client) -> RocCompany:
    r = ctx.db.scalar(select(RocCompany).where(RocCompany.client_id == c.id).execution_options(populate_existing=True))
    if r is None:
        raise HTTPException(409, "Start the company record first")
    return r


def _events(ctx: Ctx, cid: int) -> list[RocEvent]:
    return list(ctx.db.scalars(select(RocEvent).where(RocEvent.client_id == cid).order_by(RocEvent.on, RocEvent.pos, RocEvent.id).execution_options(populate_existing=True)))


def _sure(events: list[RocEvent]) -> list[RocEvent]:
    return [e for e in events if e.confirmed_at is not None]


def _people(ctx: Ctx, cid: int) -> dict[int, dict]:
    return {p.id: _person(p) for p in ctx.db.scalars(select(RocPerson).where(RocPerson.client_id == cid).order_by(RocPerson.name))}


def _person(p: RocPerson) -> dict:
    return {**{k: "" for k in rc.PERSON}, **(p.data or {}), "id": p.id, "name": p.name, "folio": p.folio, "pan": decrypt(p.pan) if p.pan else ""}


def _names(people: dict[int, dict]) -> dict[int, str]:
    return {i: p["name"] for i, p in people.items()}


def _done(ctx: Ctx, cid: int) -> dict[str, dict]:
    return {d.key: {"srn": d.srn, "on": d.on, "by": d.by} for d in ctx.db.scalars(select(RocDone).where(RocDone.client_id == cid))}


PARTNER = "This is passed and recorded. Contact your reporting partner to edit this."
LOCKED = "This is marked as done, so it is locked. Only a Super Admin can take it back or delete it."


def _super(ctx: Ctx) -> None:
    """What is done stays. Firm admins are the Super Admins of the work tracker (app.user_access); its Admins are members here."""
    if not ctx.is_firm_admin:
        raise HTTPException(403, LOCKED)


def _rules(ctx: Ctx, firm_id: int) -> dict[str, dict]:
    return {r.key: r.data for r in ctx.db.scalars(select(RocRule).where(RocRule.firm_id == firm_id))}


def _log(ctx: Ctx, action: str, c: Client, what: str, eid: Any, /, **after) -> None:
    audit(ctx.db, ctx.user, f"roc.{action}", what, eid, firm_id=c.firm_id, client_id=c.id, after=after or None)


def _replay(c: Client, events: list, until: date | None = None) -> rc.State:
    return rc.replay(events, c.entity_type == rc.LLP, until)


def _office(r: RocCompany, s: rc.State) -> str:
    return s.offices[-1]["address"] if s.offices else r.data.get("office", "")


def _head(c: Client, r: RocCompany, s: rc.State) -> dict:
    return {"name": c.name, "id_label": "LLPIN" if c.entity_type == rc.LLP else "CIN", "id_no": r.data.get("cin", ""), "office": _office(r, s), "incorporated": r.data.get("incorporated")}


NEED = {"director": ("din", "father", "dob", "address", "nationality", "occupation"), "member": ("pan", "father", "address", "email", "nationality", "occupation"), "partner": ("pan", "father", "address", "email", "nationality", "occupation")}
WORD = {"din": "DIN", "father": "father's, mother's or spouse's name", "dob": "date of birth", "address": "address", "nationality": "nationality", "occupation": "occupation", "pan": "PAN", "email": "email", "cin": "CIN"}


def _lacks(p: dict, role: str) -> list[str]:
    body = p["kind"] == "body"
    want = [k for k in NEED[role] if not (body and k in ("father", "occupation", "dob"))]
    return [WORD[k] for k in want if not p[k] and not (k == "pan" and body and p["cin"])]


def _missing(c: Client, r: RocCompany, s: rc.State, people: dict[int, dict], today: date) -> list[dict]:
    """What a register or a form asks for and the record doesn't have. person: whose details to open; kind: the change to record."""
    out = []
    llp = c.entity_type == rc.LLP
    if not r.data.get("cin"):
        out.append({"text": "LLPIN" if llp else "CIN", "details": True})
    if not _office(r, s):
        out.append({"text": "Registered office", "details": True})
    if llp:
        if not s.now_partners():
            out.append({"text": "Partners and their contribution", "kind": "terms"})
    else:
        if not s.classes:
            out.append({"text": "Authorised capital", "kind": "capital"})
        if not s.lots:
            out.append({"text": "Shareholders", "kind": "allot"})
        elif c.entity_type == "private_company" and len({x.who for x in s.lots}) < 2:
            out.append({"text": "A second shareholder. A private company needs two", "kind": "allot"})
        on_board = [d for d in s.sitting() if "director" in d["post"].lower()]
        if len(on_board) < (1 if c.entity_type == "opc" else 2):
            out.append({"text": "Directors" if not on_board else "A second director. A private company needs two", "kind": "director_in"})
        y = du.fy_of(today) - 1
        if c.entity_type == "private_company" and y >= max(du.FIRST_FY, du.first_fy(date.fromisoformat(r.data["incorporated"]))):
            by = date(y + 1, 12, 31) if y == du.first_fy(date.fromisoformat(r.data["incorporated"])) else date(y + 1, 9, 30)
            if today > by and not any(m["type"] == "AGM" and m["fy"] == du.fy(y) for m in s.meetings):
                out.append({"text": f"Date of the AGM for FY {du.fy(y)}", "kind": "meeting"})
    roles: dict[int, list[str]] = {}
    for who in {x.who for x in s.lots}:
        roles.setdefault(who, []).append("member")
    for d in s.sitting():
        roles.setdefault(d["who"], []).append("director")
    for who in s.now_partners():
        roles.setdefault(who, []).append("partner")
    for who, mine in roles.items():
        lacks = list(dict.fromkeys(x for m in mine for x in _lacks(people[who], m)))
        if c.entity_type == "opc" and "member" in mine and not people[who]["nominee"]:
            lacks.append("nominee, as it is an OPC")
        if who in s.now_partners() and s.now_partners()[who]["designated"] and not people[who]["din"]:
            lacks.append("DPIN")
        if lacks:
            out.append({"text": f"{people[who]['name']}: {', '.join(lacks)}", "person": who})
    return out


def _plain(t: str) -> str:
    return sh.key(t or "")


def _differs(c: Client, r: RocCompany, s: rc.State, people: dict[int, dict]) -> list[str]:
    """Where Work Tracker or Financial statements say something else. Nothing is changed by itself."""
    out, t, fs = [], c.tracker_details or {}, c.fs_profile or {}
    label = "LLPIN" if c.entity_type == rc.LLP else "CIN"
    for name, no, address in (("Work Tracker", t.get("cin"), t.get("address")), ("Financial statements", fs.get("id_no"), fs.get("address"))):
        if no and r.data.get("cin") and _plain(no) != _plain(r.data["cin"]):
            out.append(f"{label} is {no} in {name}")
        if address and _office(r, s) and _plain(address) != _plain(_office(r, s)):
            out.append(f"The registered office is different in {name}: {' '.join(address.split())}")
    on = {d["who"] for d in s.sitting()} | set(s.now_partners())
    here = [people[i] for i in on]
    for p in t.get("people") or [] if on else []:
        if p.get("din") and not any((h["din"] and h["din"] == p["din"]) or _plain(h["name"]) == _plain(p["name"]) for h in here):
            out.append(f"{p['name']} is a {'partner' if c.entity_type == rc.LLP else 'director'} in Work Tracker, not here")
    if c.entity_type == rc.LLP and s.now_partners():
        mine = {_plain(people[i]["name"]): x["share"] for i, x in s.now_partners().items()}
        for p in fs.get("signatories") or []:
            k = _plain(p.get("name", ""))
            if p.get("share") is not None and k in mine and mine[k] != rc.D(str(p["share"])):
                out.append(f"Profit share of {p['name']} is {rc.inr(p['share'])}% in Financial statements")
    return out


# ---- all companies ------------------------------------------------------------------------------------------------------------
def _all(ctx: Ctx) -> tuple[list[dict], list[dict]]:
    """Every company the person may open: those with a record, the nearest date first, and those without one."""
    db, today = ctx.db, date.today()
    q = select(Client).order_by(Client.name)
    if not ctx.is_firm_admin:
        q = q.where(Client.id.in_(select(Grant.client_id).where(Grant.user_id == ctx.user.id, Grant.action == "view", Grant.module.in_(FILE_MODULES))))
    clients = list(db.scalars(q))
    ids = [c.id for c in clients]

    def by_client(model) -> dict[int, list]:
        out: dict[int, list] = {}
        for x in db.scalars(select(model).where(model.client_id.in_(ids or [0])).order_by(model.id)):
            out.setdefault(x.client_id, []).append(x)
        return out

    companies_, events, people, done, rules = by_client(RocCompany), by_client(RocEvent), by_client(RocPerson), by_client(RocDone), {}
    rows, rest = [], []
    for c in clients:
        guess = c.entity_type or GUESS.get(known.entity_of((c.tracker_details or {}).get("entity", "")))
        r = companies_.get(c.id, [None])[0]
        if r is None or c.entity_type not in TYPES:
            if guess in TYPES or c.entity_type is None:  # one without a type is asked for it at the start
                rest.append({"id": c.id, "name": c.name, "type": guess})
            continue
        mine, rule = events.get(c.id, []), rules.setdefault(c.firm_id, None) or _rules(ctx, c.firm_id)
        rules[c.firm_id] = rule
        s, who = _replay(c, _sure(mine)), {p.id: _person(p) for p in people.get(c.id, [])}
        ds = du.dues(s, mine, c.entity_type, c.small_company, date.fromisoformat(r.data["incorporated"]), {d.key: {"srn": d.srn, "on": d.on, "by": d.by} for d in done.get(c.id, [])}, rule, today)
        left = [d for d in ds if d["state"] != "done"]
        rows.append({"id": c.id, "name": c.name, "type": c.entity_type, "small": c.small_company, "id_no": r.data.get("cin", ""), "missing": len(_missing(c, r, s, who, today)), "overdue": sum(d["state"] == "overdue" for d in left), "soon": sum(d["state"] == "soon" for d in left),
                     "next": left[0] if left else None, "left": left, "drafts": sum(e.confirmed_at is None for e in mine)})
    return sorted(rows, key=lambda x: (x["next"] is None, x["next"]["by"] if x["next"] else today, x["name"])), rest


@router.get("/companies")
def companies(ctx: Ctx = Depends(current_ctx)):
    rows, rest = _all(ctx)
    return {"companies": [{k: v for k, v in r.items() if k != "left"} for r in rows], "not_started": rest}


@router.get("/companies.xlsx")
def companies_sheet(ctx: Ctx = Depends(current_ctx)):
    """One row for each thing that is due."""
    say = {"private_company": "Private company", "opc": "OPC", "llp": "LLP", "overdue": "Overdue", "soon": "Due in 30 days", "later": "Later"}
    return _file(plain_sheet("What is due", ["Company", "CIN or LLPIN", "Type", "Form", "For", "Last date", "Now"], [[r["name"], r["id_no"], say[r["type"]], d["form"], d["what"], rc.dmy(d["by"]), say[d["state"]]] for r in _all(ctx)[0] for d in r["left"]]), "ROC due dates.xlsx")


# ---- the record -----------------------------------------------------------------------------------------------------------------
def _suggest(c: Client) -> dict:
    """What the app has already, for the first page of a new record."""
    t, fs = c.tracker_details or {}, c.fs_profile or {}
    return {"type": c.entity_type or GUESS.get(known.entity_of(t.get("entity", ""))), "type_set": c.entity_type is not None, "small": c.small_company, "cin": t.get("cin") or fs.get("id_no") or "", "office": " ".join((t.get("address") or fs.get("address") or "").split()), "email": t.get("email") or "", "phone": t.get("mobile") or "",
            "from": [n for n, x in (("Work Tracker", t), ("Financial statements", fs)) if x], "people": [p["name"] for p in t.get("people") or [] if p.get("name")]}


def _event(e: RocEvent, names: dict[int, str], papers: dict[int, list]) -> dict:
    title, detail = rc.line(e, names)
    return {"id": e.id, "kind": e.kind, "label": rc.KINDS[e.kind][1], "on": e.on, "title": title, "detail": detail, "data": e.data, "source": e.source, "confirmed_by": e.confirmed_by, "confirmed_at": e.confirmed_at, "cancelled_by": e.cancelled_by, "cancelled_at": e.cancelled_at, "cancel_reason": e.cancel_reason, "files": papers.get(e.id, [])}


@router.get("/clients/{cid}")
def record(cid: int, ctx: Ctx = Depends(current_ctx)):
    c, today = _client(ctx, cid), date.today()
    r = ctx.db.scalar(select(RocCompany).where(RocCompany.client_id == c.id))
    can = {a: any(has_permission(ctx, c.id, m, a) for m in FILE_MODULES) for a in ("prepare", "approve")}
    if r is None or c.entity_type not in TYPES:
        return {"started": False, "name": c.name, "suggest": _suggest(c), "can": can}
    events, people = _events(ctx, c.id), _people(ctx, c.id)
    s, names, papers, pages = _replay(c, _sure(events)), _names(people), {}, {}
    for f in ctx.db.scalars(select(RocFile).where(RocFile.client_id == c.id).order_by(RocFile.id)):
        x = {"id": f.id, "name": f.filename, "by": f.added_by, "at": f.added_at}
        (papers.setdefault(f.event_id, []) if f.event_id else pages.setdefault(f.register, [])).append(x)
    used = {i for e in events for i in rc.people_in(e.kind, e.data)}
    llp = c.entity_type == rc.LLP
    missing = _missing(c, r, s, people, today)
    inc = date.fromisoformat(r.data["incorporated"])
    sit = {"members": ("member", {x.who for x in s.lots}), "directors": ("director", {d["who"] for d in s.sitting()}), "partners": ("partner", set(s.now_partners()))}
    lacks = {k: sum(bool(_lacks(people[i], role)) for i in ids) for k, (role, ids) in sit.items()}
    regs = [{"lacks": lacks.get(k, 0), "unsigned": sum(x["signed_on"] is None for x in s.contracts) if k == "contracts" else 0, "key": k, "name": v[0], "form": v[1], "law": v[2], "last": rg.last(s, k), "pages": pages.get(k, [])} for k, v in rg.REGISTERS.items() if (v[3] == "llp") == llp]
    partner = lambda i, p: {"who": i, "since": p["since"], "left": p["left"], "reason": p["reason"], **p["rows"][-1]}  # noqa: E731
    return {
        "started": True, "can": can, "name": c.name, "type": c.entity_type, "small": c.small_company, **{k: r.data.get(k, "") for k in rc.COMPANY}, "office_now": _office(r, s), "mca": r.data.get("mca"), "people": [{**p, "used": i in used} for i, p in people.items()],
        "classes": [{"cls": k, "face": v["face"], "shares": v["shares"], "issued": s.issued(k)} for k, v in s.classes.items()], "paid_up": s.paid_up(), "holders": len({x.who for x in s.lots}), "demat": any(x.cert is None for x in s.lots), "paper": any(x.cert for x in s.lots),
        "certificates": [{**x, "nos": rc.said(x["nos"]), "shares": rc.size(x["nos"])} for x in sorted(s.certs, key=lambda x: (x["cls"], len(x["no"]), x["no"]))],
        "directors": [{k: x.get(k) for k in ("who", "post", "from", "to", "reason")} for x in s.directors], "partners": [partner(i, p) for i, p in s.partners.items()], "declared": s.declared, "auditors": s.auditors, "offices": s.offices, "meetings": s.meetings[::-1],
        "charges": [{"id": i, "holder": x["holder"], "on": x["on"], "amount": x["now"], "property": x["property"], "charge_id": x["charge_id"], "ended": x["ended"]} for i, x in s.charges.items()],
        "loans": [{"id": i, "text": f"{x['nature']}, {x['party']}, ₹{rc.inr(x['amount'])}", "ended": x["ended"]} for i, x in s.loans.items()], "sbos": [{"who": x["who"], "to": x["to"]} for x in s.sbos],
        "events": [_event(e, names, papers) for e in sorted(events, key=lambda e: (e.confirmed_at is None, e.on, e.pos or 0), reverse=True)], "missing": missing, "differs": _differs(c, r, s, people),
        "dues": du.dues(s, events, c.entity_type, c.small_company, inc, _done(ctx, c.id), _rules(ctx, c.firm_id), today), "registers": regs,
        "kinds": [{"kind": k, "label": v[1], "date": v[2]} for k, v in rc.KINDS.items() if c.entity_type in v[3] and k not in rc.BY_WORK], "years": [du.fy(y) for y in range(du.first_fy(inc), du.fy_of(today) + 1)][::-1][:12],
    }


class StartIn(BaseModel):
    type: Literal["private_company", "opc", "llp"]
    small: bool = False
    cin: str = Field("", max_length=30)
    incorporated: date
    roc: str = Field("", max_length=80)
    office: str = Field("", max_length=600)
    email: str = Field("", max_length=254)
    phone: str = Field("", max_length=30)
    isin: str = Field("", max_length=40)
    signs_name: str = Field("", max_length=200)
    signs_as: str = Field("", max_length=80)


@router.put("/clients/{cid}")
def save_record(cid: int, body: StartIn, ctx: Ctx = Depends(current_ctx)):
    """Starts the record, or changes its details. The office of a company that has moved is changed by recording the move."""
    c = _client(ctx, cid, "prepare", lock=True)
    r = ctx.db.scalar(select(RocCompany).where(RocCompany.client_id == c.id))
    if body.incorporated > date.today():
        raise HTTPException(400, "The date of incorporation is in the future")
    events = _events(ctx, c.id)
    if any(e.on < body.incorporated and e.cancelled_at is None for e in events):
        raise HTTPException(400, "There are entries before this date of incorporation")
    if c.entity_type != body.type and events and rc.LLP in (c.entity_type, body.type):
        raise HTTPException(409, "A company with entries can't be changed to an LLP, or an LLP to a company")
    data = {k: " ".join(v.split()) if isinstance(v := getattr(body, k), str) else v.isoformat() for k in rc.COMPANY}
    data["cin"] = data["cin"].upper()
    if r is not None and r.data.get("mca"):  # what MCA had when it was last looked at (app.api.roc_mca)
        data["mca"] = r.data["mca"]
    first, was = r is None, {"type": c.entity_type, "small": c.small_company, **(r.data if r else {})}
    if first:
        r = RocCompany(firm_id=c.firm_id, client_id=c.id)
        ctx.db.add(r)
        for p in (c.tracker_details or {}).get("people") or []:  # names to choose from; nobody becomes a director by it
            if p.get("name"):
                ctx.db.add(RocPerson(firm_id=c.firm_id, client_id=c.id, name=p["name"][:200], pan=encrypt(p["pan"].upper()) if p.get("pan") else None,
                                     data={k: " ".join(str(p[k]).split()) for k in ("din", "father", "dob", "address", "email", "mobile") if p.get(k)} | {"kind": "person"}))
    r.data, c.entity_type, c.small_company = data, body.type, body.small and body.type != "llp"
    audit(ctx.db, ctx.user, "roc.start" if first else "roc.details", "client", c.id, firm_id=c.firm_id, client_id=c.id, before=was, after={"type": body.type, "small": body.small, **data})
    return {"ok": True}


# ---- people ------------------------------------------------------------------------------------------------------------------------
class PersonIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["person", "body"] = "person"
    folio: str = Field("", max_length=20)
    pan: str = Field("", pattern=r"^([A-Za-z]{5}\d{4}[A-Za-z])?$")
    din: str = Field("", pattern=r"^(\d{8})?$")
    cin: str = Field("", max_length=30)
    father: str = Field("", max_length=200)
    dob: date | None = None
    occupation: str = Field("", max_length=100)
    nationality: str = Field("", max_length=60)
    address: str = Field("", max_length=600)
    email: str = Field("", max_length=254)
    mobile: str = Field("", max_length=20)
    former: str = Field("", max_length=200)
    joint: str = Field("", max_length=300)
    guardian: str = Field("", max_length=200)
    nominee: str = Field("", max_length=300)
    nominee_on: date | None = None
    others: str = Field("", max_length=1000)


def _fill(ctx: Ctx, c: Client, p: RocPerson, v: PersonIn) -> None:
    d = {k: x.isoformat() if isinstance(x, date) else " ".join((x or "").split()) for k in rc.PERSON for x in (getattr(v, k),)}
    p.name, p.folio, p.data, p.pan = " ".join(v.name.split()), v.folio.strip() or None, {k: x for k, x in d.items() if x}, encrypt(v.pan.upper()) if v.pan else None
    if not p.name:
        raise HTTPException(400, "Type the name")
    if v.dob and v.dob >= date.today():
        raise HTTPException(400, "The date of birth is not in the past")
    for o in ctx.db.scalars(select(RocPerson).where(RocPerson.client_id == c.id, RocPerson.id != (p.id or 0))):
        if p.folio and o.folio == p.folio:
            raise HTTPException(409, f"Folio {p.folio} belongs to {o.name}")
        if d["din"] and (o.data or {}).get("din") == d["din"]:
            raise HTTPException(409, f"This DIN belongs to {o.name}")
        if v.pan and o.pan and decrypt(o.pan) == v.pan.upper():
            raise HTTPException(409, f"This PAN belongs to {o.name}")


@router.post("/clients/{cid}/people")
def add_person(cid: int, body: PersonIn, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare", lock=True)
    _company(ctx, c)
    p = RocPerson(firm_id=c.firm_id, client_id=c.id)
    _fill(ctx, c, p, body)
    ctx.db.add(p)
    ctx.db.flush()
    _log(ctx, "person_add", c, "roc_person", p.id, name=p.name)
    return {"id": p.id}


def _one(ctx: Ctx, pid: int) -> tuple[RocPerson, Client]:
    p = ctx.db.get(RocPerson, pid)
    if p is None:
        raise HTTPException(404, "This person is not there any more")
    return p, _client(ctx, p.client_id, "prepare", lock=True)


@router.put("/people/{pid}")
def change_person(pid: int, body: PersonIn, ctx: Ctx = Depends(current_ctx)):
    p, c = _one(ctx, pid)
    was = _person(p)
    if was["folio"] and not body.folio.strip() and any(pid in rc.people_in(e.kind, e.data) for e in _sure(_events(ctx, c.id))):
        raise HTTPException(400, "The folio can't be left empty")
    _fill(ctx, c, p, body)
    now = _person(p)
    changed = {k: now[k] for k in now if k != "pan" and now[k] != was[k]}
    audit(ctx.db, ctx.user, "roc.person", "roc_person", p.id, firm_id=c.firm_id, client_id=c.id, before={k: was[k] for k in changed}, after={**changed, **({"pan": "changed"} if now["pan"] != was["pan"] else {})})
    return {"id": p.id}


@router.delete("/people/{pid}")
def drop_person(pid: int, ctx: Ctx = Depends(current_ctx)):
    p, c = _one(ctx, pid)
    if any(pid in rc.people_in(e.kind, e.data) for e in _events(ctx, c.id)):
        raise HTTPException(409, f"{p.name} is named in an entry, so the details stay")
    _log(ctx, "person_delete", c, "roc_person", p.id, name=p.name)
    ctx.db.delete(p)
    return {"ok": True}


# ---- changes ------------------------------------------------------------------------------------------------------------------------
class EventIn(BaseModel):
    kind: str
    on: date
    data: dict


def _words(x: ValidationError) -> str:
    e = x.errors()[0]
    where = {"on": "date", "cls": "class of shares", "nos": "share numbers", "giver": "from", "to": "to", "who": "name", "post": "post", "frn": "registration number", "face": "face value", "rows": "rows", "lines": "rows"}
    name = next((str(p) for p in reversed(e["loc"]) if isinstance(p, str)), "")
    say = {"missing": "is missing", "greater_than": "must be more than 0", "string_too_short": "is missing", "string_too_long": "is too long", "too_short": "needs more rows"}.get(e["type"], "is not right")
    return f"{where.get(name, name.replace('_', ' ')).capitalize()} {say}"


def _typed(ctx: Ctx, c: Client, r: RocCompany, body: EventIn) -> dict:
    if body.kind not in rc.KINDS or c.entity_type not in rc.KINDS[body.kind][3]:
        raise HTTPException(400, "This change is not for this type of company")
    try:
        data = rc.typed(body.kind, body.data).model_dump(mode="json")
    except ValidationError as x:
        raise HTTPException(400, _words(x)) from x
    if body.on > date.today():
        raise HTTPException(400, "The date is in the future. Record a change after it has happened.")
    if body.on < date.fromisoformat(r.data["incorporated"]):
        raise HTTPException(400, f"The date is before the incorporation on {rc.dmy(date.fromisoformat(r.data['incorporated']))}")
    mine = set(ctx.db.scalars(select(RocPerson.id).where(RocPerson.client_id == c.id)))
    if not rc.people_in(body.kind, data) <= mine:
        raise HTTPException(400, "Choose a person from the list")
    return data


class _New:
    """A change that is not saved yet, for the preview."""

    def __init__(self, kind: str, on: date, data: dict, pos: int, id_: int = 0):
        self.id, self.kind, self.on, self.data, self.pos, self.cancelled_at, self.confirmed_at, self.source = id_, kind, on, data, pos, None, datetime.now(timezone.utc), "app"


def _try(c: Client, events: list[RocEvent], kind: str, on: date, data: dict, id_: int = 0) -> tuple[dict, rc.State, rc.State, int]:
    """(the change with its numbers, the position before and after it, its place in the order). Later entries must still hold."""
    sure = _sure(events)
    pos = max((e.pos or 0 for e in sure), default=0) + 1
    try:
        before = _replay(c, sure, on)
        full = rc.complete(before, _replay(c, sure), kind, data)
        new = _New(kind, on, full, pos, id_)
        after = _replay(c, [*sure, new], on)
        _replay(c, [*sure, new])
        if c.entity_type == "opc" and len({x.who for x in after.lots}) > 1:
            raise rc.Bad("An OPC has only one member. Convert it to a private company first")
    except rc.Bad as x:
        raise HTTPException(409, str(x)) from x
    return full, before, after, pos


def _checks(c: Client, kind: str, on: date, d: Any, before: rc.State, after: rc.State, people: dict[int, dict]) -> list[dict]:
    ok, look, n = (lambda t: {"ok": True, "text": t}), (lambda t: {"ok": False, "text": t}), _names(people)
    out = []
    if kind in ("transfer", "reduce"):
        out.append(ok(f"{n[d.giver]} holds {rc.inr(before.held(d.giver, d.cls))} {d.cls} shares, enough for this"))
    if kind == "transfer" and d.how != "transmission":
        if d.demat:
            out.append(look("In demat the transfer is made by the depository. See that its statement shows it."))
        elif d.sh4_date and d.sh4_received:
            late = (d.sh4_received - d.sh4_date).days
            out.append(ok("SH-4 reached the company within 60 days of its date") if 0 <= late <= 60 else look(f"SH-4 reached the company {late} days after its date. The limit is 60 days."))
            if on < d.sh4_received:
                out.append(look("The Board approval is before SH-4 reached the company"))
        else:
            out.append(look("Add the two dates of form SH-4"))
        out.append(look("Look at the articles: do other shareholders have the first right to buy?"))
    if kind == "transfer" and d.how == "transmission":
        out.append(look("See the succession certificate, probate or legal heir papers"))
    if kind in ("allot", "transfer") and not d.demat and c.entity_type == "private_company":
        out.append(ok("Small company, so shares can be on paper certificates") if c.small_company else look("A private company that is not small must issue and transfer shares in demat (rule 9B). See that this one may still use paper."))
    if kind == "allot":
        cl = after.classes[d.cls]
        out.append(ok(f"Within the authorised capital: {rc.inr(after.issued(d.cls))} of {rc.inr(cl['shares'])} {d.cls} shares"))
        if d.how == "private":
            out.append(look("Private placement needs a special resolution (MGT-14), offer letter PAS-4 and money by bank"))
        if d.how == "rights":
            out.append(look("Rights issue: see the offer letters, and the dates they were open"))
        if d.price is not None and d.price < cl["face"] and d.how != "bonus":
            out.append(look("The price is under the face value. Shares can't be issued at a discount."))
    if kind == "allot" and c.entity_type == "private_company" and (m := len({x.who for x in after.lots})) > 200:
        out.append(look(f"The company would have {m} members. A private company can have 200."))
    if kind in ("transfer", "reduce") and c.entity_type == "private_company" and len({x.who for x in after.lots}) < 2:
        out.append(look("Only one shareholder would be left. A private company needs two."))
    if kind in ("allot", "transfer", "terms"):
        role = "partner" if kind == "terms" else "member"
        for i in {x.to for x in d.lines} if kind == "allot" else {d.to} if kind == "transfer" else {r.who for r in d.rows}:
            if lacks := _lacks(people[i], role):
                out.append(look(f"{n[i]}: add {', '.join(lacks)}"))
    if kind == "director_in" and "director" in d.post.lower():
        if lacks := _lacks(people[d.who], "director"):
            out.append(look(f"{n[d.who]}: add {', '.join(lacks)}"))
        out.append(look("Keep the consent DIR-2 and the declaration DIR-8"))
    if kind == "director_out" and c.entity_type == "private_company" and sum("director" in x["post"].lower() for x in after.sitting()) < 2:
        out.append(look("Fewer than two directors would be left. A private company needs two."))
    if kind == "certificate" and d.why == "lost or destroyed":
        out.append(look("A duplicate needs the Board's consent, an indemnity and proof of loss"))
    if kind == "declared":
        out.append(look("Keep both forms, 4B and 4C, with the signed papers"))
    if kind == "contract":
        out.append(ok("At arm's length") if d.arms_length else look("Not at arm's length. Board approval is needed, and the members' approval over the limits of section 188."))
    return out


def _effect(c: Client, kind: str, before: rc.State, after: rc.State, d: Any, people: dict[int, dict]) -> dict:
    """{heads, rows, total}: the position before and after, and the entries the change makes."""
    n, rows, heads, total, makes = _names(people), [], [], None, []
    if kind in ("allot", "transfer", "reduce"):
        heads = [f"{d.cls} shares", "Before", "After"]
        for i in sorted({x.who for x in before.lots + after.lots if x.cls == d.cls}, key=lambda i: n[i]):
            rows.append([n[i], rc.inr(before.held(i, d.cls)), rc.inr(after.held(i, d.cls))])
        total = ["Total", rc.inr(before.issued(d.cls)), rc.inr(after.issued(d.cls))]
        makes.append("Register of members")
        if {x["who"] for x in after.directors} & rc.people_in(kind, d.model_dump(mode="json")):
            makes.append("Register of directors, their shareholding")
        new, gone = sorted((x["no"] for x in after.certs[len(before.certs):]), key=lambda n: (len(n), n)), [x["no"] for x, y in zip(before.certs, after.certs) if x["ended"] is None and y["ended"]]
        if gone:
            makes.append(f"Certificate {' and '.join(gone)} cancelled")
        if new:
            makes.append(f"{'Certificates' if len(new) > 1 else 'Certificate'} {', '.join(new[:12])}{' and more' if len(new) > 12 else ''} ready to print")
    elif kind == "terms":
        heads = ["Partner", "Contribution before", "After", "Profit share before", "After"]
        a, b = before.now_partners(), after.now_partners()
        cell = lambda x, k, t: t(x[k]) if x else "0"  # noqa: E731
        for i in dict.fromkeys([*a, *b]):
            rows.append([n[i], cell(a.get(i), "contribution", rc.inr), cell(b.get(i), "contribution", rc.inr), cell(a.get(i), "share", lambda v: f"{rc.inr(v)}%"), cell(b.get(i), "share", lambda v: f"{rc.inr(v)}%")])
        total = ["Total", *(rc.inr(sum(x["contribution"] for x in y.values())) for y in (a, b)), "100%" if a else "0", "100%"]
        makes.append("Register of partners")
    elif kind == "capital":
        heads = ["Class", "Before", "After"]
        for k in dict.fromkeys([*before.classes, *after.classes]):
            rows.append([f"{k}, ₹{rc.inr((after.classes.get(k) or before.classes[k])['face'])}", *(rc.inr(x.classes[k]["shares"]) if k in x.classes else "0" for x in (before, after))])
    for k, v in rg.KIND_OF.items():
        if kind in v and k not in ("members", "partners") and (rg.REGISTERS[k][3] == "llp") == (c.entity_type == rc.LLP) and kind not in ("allot", "transfer", "reduce"):
            makes.append(f"Register: {rg.REGISTERS[k][0]}")
    return {"heads": heads, "rows": rows, "total": total, "makes": makes}


@router.post("/clients/{cid}/preview")
def preview(cid: int, body: EventIn, ctx: Ctx = Depends(current_ctx)):
    """What a change would do. Nothing is saved."""
    c = _client(ctx, cid)
    r, events, people = _company(ctx, c), _events(ctx, c.id), _people(ctx, c.id)
    full, before, after, pos = _try(c, events, body.kind, body.on, _typed(ctx, c, r, body))
    d = rc.typed(body.kind, full)
    new = _New(body.kind, body.on, full, pos)
    mine = [x for x in du.dues(after, [*_sure(events), new], c.entity_type, c.small_company, date.fromisoformat(r.data["incorporated"]), {}, _rules(ctx, c.firm_id), date.today()) if x["event"] == 0]
    if body.kind in ("allot", "transfer", "terms"):
        mine.insert(0, {"form": "Entry in the register", "by": body.on + timedelta(days=7)})
    return {"data": full, **_effect(c, body.kind, before, after, d, people), "checks": _checks(c, body.kind, body.on, d, before, after, people), "todo": [{"form": x["form"], "by": x["by"]} for x in mine]}


@router.post("/clients/{cid}/events")
def add_event(cid: int, body: EventIn, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare", lock=True)
    data = _typed(ctx, c, _company(ctx, c), body)
    e = RocEvent(firm_id=c.firm_id, client_id=c.id, kind=body.kind, on=body.on, data=data, created_by=ctx.user.id)
    ctx.db.add(e)
    ctx.db.flush()
    _log(ctx, "draft", c, "roc_event", e.id, kind=e.kind, on=e.on)
    return {"id": e.id}


def _draft(ctx: Ctx, eid: int, action: str = "prepare") -> tuple[RocEvent, Client]:
    e = ctx.db.get(RocEvent, eid)
    if e is None:
        raise HTTPException(404, "This entry is not there any more")
    c = _client(ctx, e.client_id, action, lock=True)
    ctx.db.refresh(e)
    return e, c


@router.put("/events/{eid}")
def change_event(eid: int, body: EventIn, ctx: Ctx = Depends(current_ctx)):
    e, c = _draft(ctx, eid)
    if e.confirmed_at is not None:
        raise HTTPException(409, "This entry is confirmed, so it can't be changed. Cancel it with the reason and enter it again.")
    e.data, e.kind, e.on = _typed(ctx, c, _company(ctx, c), body), body.kind, body.on
    _log(ctx, "draft", c, "roc_event", e.id, kind=e.kind, on=e.on)
    return {"id": e.id}


@router.delete("/events/{eid}")
def drop_event(eid: int, background: BackgroundTasks, ctx: Ctx = Depends(current_ctx)):
    e, c = _draft(ctx, eid)
    if e.confirmed_at is not None:
        raise HTTPException(409, "This entry is confirmed, so it stays. Cancel it with the reason.")
    background.add_task(files.remove, list(ctx.db.scalars(select(RocFile.storage_key).where(RocFile.event_id == e.id))))
    _log(ctx, "draft_delete", c, "roc_event", e.id, kind=e.kind, on=e.on)
    ctx.db.execute(delete(RocFile).where(RocFile.event_id == e.id))
    ctx.db.delete(e)
    return {"ok": True}


def _folios(ctx: Ctx, c: Client, ids: list[int]) -> None:
    """A folio for each new holder or partner, after the highest number there is."""
    people = {p.id: p for p in ctx.db.scalars(select(RocPerson).where(RocPerson.client_id == c.id))}
    at = max((int(p.folio) for p in people.values() if p.folio and p.folio.isdigit()), default=0)
    for i in dict.fromkeys(ids):
        if not people[i].folio:
            at += 1
            people[i].folio = str(at)


def _takers(kind: str, data: dict) -> list[int]:
    return [x["to"] for x in data["lines"]] if kind == "allot" else [data["to"]] if kind in ("transfer", "reissue") else [x["who"] for x in data["rows"]] if kind == "terms" else []


@router.post("/events/{eid}/confirm")
def confirm(eid: int, ctx: Ctx = Depends(current_ctx)):
    e, c = _draft(ctx, eid, "approve")
    if e.confirmed_at is not None:
        raise HTTPException(409, "This entry is already confirmed")
    data = _typed(ctx, c, _company(ctx, c), EventIn(kind=e.kind, on=e.on, data=e.data))
    e.data, _, _, e.pos = _try(c, _events(ctx, c.id), e.kind, e.on, data, e.id)
    e.confirmed_by, e.confirmed_at = ctx.user.name, datetime.now(timezone.utc)
    _folios(ctx, c, _takers(e.kind, e.data))
    _log(ctx, "confirm", c, "roc_event", e.id, kind=e.kind, on=e.on)
    return {"ok": True}


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/events/{eid}/cancel")
def cancel_entry(eid: int, body: ReasonIn, ctx: Ctx = Depends(current_ctx)):
    """An entry made by a meeting, or by what it decided, is passed: only a Super Admin takes it back."""
    e, c = _draft(ctx, eid, "approve")
    made = ctx.db.scalar(select(RocMeeting.id).where(RocMeeting.event_id == e.id).limit(1)) is not None or any(w.event_id == e.id or any(e.id in (v.get("event"), *(v.get("more") or [])) for v in (w.data.get("marks") or {}).values()) for w in ctx.db.scalars(select(RocWork).where(RocWork.client_id == c.id)))
    if made and not ctx.is_firm_admin:
        raise HTTPException(403, PARTNER)
    return cancel(eid, body, ctx)


def cancel(eid: int, body: ReasonIn, ctx: Ctx) -> dict:
    """A mistake: the entry stops counting but stays to be seen in the register, with the reason."""
    e, c = _draft(ctx, eid, "approve")
    if e.confirmed_at is None or e.cancelled_at is not None:
        raise HTTPException(409, "Only a confirmed entry can be cancelled, and only once")
    done = _done(ctx, c.id)
    fy = e.data.get("fy") if e.kind == "meeting" else None
    signed = e.kind == "meeting" and ctx.db.scalar(select(RocFile.id).join(RocMeeting, RocFile.register == func.concat("meeting:", RocMeeting.id)).where(RocMeeting.event_id == e.id, RocFile.client_id == c.id).limit(1))
    if signed or any(k.endswith(f":{e.id}") for k in done) or fy and (f"aoc4:{fy}" in done or f"mgt7:{fy}" in done):
        _super(ctx)
    if not body.reason.strip():
        raise HTTPException(400, "Type the reason")
    try:
        _replay(c, [x for x in _sure(_events(ctx, c.id)) if x.id != e.id])
    except rc.Bad as x:
        raise HTTPException(409, f"A later entry depends on this one. Cancel that one first. {x}") from x
    e.cancelled_by, e.cancelled_at, e.cancel_reason = ctx.user.name, datetime.now(timezone.utc), " ".join(body.reason.split())
    _log(ctx, "cancel", c, "roc_event", e.id, kind=e.kind, on=e.on, reason=e.cancel_reason)
    return {"ok": True}


# ---- signed papers --------------------------------------------------------------------------------------------------------------------
def _keep(ctx: Ctx, c: Client, file: UploadFile, **where) -> dict:
    name, data = files.read_now(file)
    kept = files.save(c.firm_id, name, data)
    f = RocFile(firm_id=c.firm_id, client_id=c.id, filename=kept["filename"], storage_key=kept["storage_key"], added_by=ctx.user.name, **where)
    ctx.db.add(f)
    ctx.db.flush()
    _log(ctx, "file", c, "roc_file", f.id, name=f.filename)
    return {"id": f.id}


@router.post("/events/{eid}/files")
def add_paper(eid: int, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    e, c = _draft(ctx, eid)
    return _keep(ctx, c, file, event_id=e.id)


@router.post("/clients/{cid}/registers/{key}/files")
def add_page(cid: int, key: str, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare")
    _company(ctx, c)
    if key not in rg.REGISTERS:
        raise HTTPException(404, "Register not found")
    return _keep(ctx, c, file, register=key)


@router.get("/files/{fid}")
def get_paper(fid: int, ctx: Ctx = Depends(current_ctx)):
    f = ctx.db.get(RocFile, fid)
    if f is None:
        raise HTTPException(404, "This file is not there any more")
    _client(ctx, f.client_id)
    return files.send(f.filename, f.storage_key)


def _final(ctx: Ctx, c: Client, register: str) -> bool:
    """Whether the work that keeps this paper is done: signed minutes, a year that is filed, or a finished work."""
    from app.api import roc_year as ry  # it is built on this module

    what, _, _ = register.partition(":")
    if what == "meeting":
        return True
    if what.startswith("y"):
        return ry.filed(ctx, c.id, what[1:])
    w = ctx.db.get(RocWork, int(what[1:])) if what[:1] == "w" and what[1:].isdigit() else None
    return w is not None and ry.look(ctx, c, w)[1]


@router.delete("/files/{fid}")
def drop_paper(fid: int, background: BackgroundTasks, ctx: Ctx = Depends(current_ctx)):
    f = ctx.db.get(RocFile, fid)
    if f is None:
        raise HTTPException(404, "This file is not there any more")
    e = ctx.db.get(RocEvent, f.event_id) if f.event_id else None
    c = _client(ctx, f.client_id, "approve" if e is None or e.confirmed_at else "prepare")
    if e and any(k.endswith(f":{e.id}") for k in _done(ctx, c.id)) or f.register and ":" in f.register and _final(ctx, c, f.register):
        _super(ctx)
    background.add_task(files.remove, [f.storage_key])
    _log(ctx, "file_delete", c, "roc_file", f.id, name=f.filename)
    ctx.db.delete(f)
    return {"ok": True}


# ---- the old registers, from Excel --------------------------------------------------------------------------------------------------------
@router.get("/template")
def template(ctx: Ctx = Depends(current_ctx)):
    return _file(sh.template(), "Company record.xlsx")


@router.post("/clients/{cid}/upload")
async def upload(cid: int, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    """Everything in the sheet, or nothing. A new upload takes the place of the last one, as long as no change was recorded in the app after it."""
    c = _client(ctx, cid, "approve", lock=True)
    r = _company(ctx, c)
    if c.entity_type == rc.LLP:
        raise HTTPException(400, "The sheet is for companies. Record the partners of an LLP here.")
    try:
        got = sh.read(await _upload(file))
    except sh.Unreadable as x:
        raise HTTPException(400, str(x)) from x
    old = _events(ctx, c.id)
    if any(e.source == "app" for e in old):
        raise HTTPException(409, "Changes are already recorded here, so the sheet can't replace them. Record the rest one by one.")
    bad: list[str] = []
    gone = [e for e in old if e.source == "upload" or (e.kind == "capital" and (got["Share capital"] or got["Shares"])) or (got["Directors"] and e.kind in ("director_in", "director_out"))]  # what MCA's data gave stays, when the sheet has nothing of it
    ctx.db.execute(delete(RocEvent).where(RocEvent.id.in_([e.id for e in gone])))
    kept = sorted((e for e in old if e not in gone and e.confirmed_at is not None), key=lambda e: e.pos or 0)
    there = {sh.key(p.name): p for p in ctx.db.scalars(select(RocPerson).where(RocPerson.client_id == c.id))}
    seen: set[str] = set()
    for n, row in got["People"]:
        name = sh.text(row["name"])
        try:
            if not name or sh.key(name) in seen:
                raise ValueError("the name is there twice" if name else "the name is missing")
            seen.add(sh.key(name))
            p = there.get(sh.key(name)) or RocPerson(firm_id=c.firm_id, client_id=c.id, name=name, data={})
            was = {k: v or None if k in ("dob", "nominee_on") else v for k, v in _person(p).items() if k in PersonIn.model_fields and v is not None}
            new = {k: sh.day(row[k]) if k in sh.DATES else sh.text(row[k]) for k in row if k != "kind" and sh.text(row[k])}
            if "din" in new:
                new["din"] = new["din"].zfill(8)
            kind = {"kind": "body" if sh.text(row["kind"]).lower().startswith("com") else "person"} if sh.text(row["kind"]) else {}
            v = PersonIn.model_validate({**was, "kind": was.get("kind") or "person", **new, **kind, "name": name})
            _fill(ctx, c, p, v)
            ctx.db.add(p)
            ctx.db.flush()
            there[sh.key(name)] = p
        except ValidationError as x:
            bad.append(f"People, row {n}: {_words(x)}")
        except ValueError as x:
            bad.append(f"People, row {n}: {x}")
        except HTTPException as x:
            bad.append(f"People, row {n}: {x.detail}")

    def who(v) -> int:
        p = there.get(sh.key(sh.text(v)))
        if p is None or p.id is None:
            raise ValueError(f"“{sh.text(v)[:40]}” is not in the sheet People" if sh.text(v) else "a name is missing")
        return p.id

    def need(v, what: str):
        if v in (None, ""):
            raise ValueError(f"{what} is missing")
        return v

    plan: list[tuple[date, int, str, str, dict]] = []  # (day, order within the day, where, kind, data)
    caps: dict[date, tuple[int, list]] = {}
    for n, row in got["Share capital"]:
        try:
            caps.setdefault(need(sh.day(row["on"]), "the date"), (n, []))[1].append({"cls": need(sh.text(row["cls"]), "the class"), "face": str(need(sh.number(row["face"]), "the face value")), "shares": int(need(sh.number(row["shares"]), "the number of shares"))})
        except ValueError as x:
            bad.append(f"Share capital, row {n}: {x}")
    plan += [(on, n, f"Share capital, row {n}", "capital", {"rows": rows}) for on, (n, rows) in caps.items()]
    lower = {k.lower(): v for k, v in sh.WHAT.items()}
    for n, row in got["Shares"]:
        try:
            on, what = need(sh.day(row["on"]), "the date"), lower.get(sh.text(row["what"]).lower())
            if what is None:
                raise ValueError(f"“{sh.text(row['what'])[:30]}” is not one of the choices for What happened")
            base = {"how": what, "cls": need(sh.text(row["cls"]), "the class")}
            shares, nos, price, paid = int(need(sh.number(row["shares"]), "the number of shares")), sh.text(row["nos"]), sh.number(row["price"]), sh.number(row["paid"])
            if what in ("transfer", "gift", "transmission"):
                plan.append((on, 10_000 + n, f"Shares, row {n}", "transfer", {**base, "giver": who(row["giver"]), "to": who(row["to"]), "shares": shares, "nos": nos, "price": None if price is None else str(price), "cert": sh.text(row["cert"]), "balance_cert": sh.text(row["balance"])}))
            elif what in rc.ALLOT_HOW:
                plan.append((on, 10_000 + n, f"Shares, row {n}", "allot", {**base, "price": None if price is None or not shares else str(round(price / shares, 2)), "lines": [{"to": who(row["to"]), "shares": shares, "nos": nos, "cert": sh.text(row["cert"]), "paid": None if paid is None else str(paid)}]}))
            else:
                plan.append((on, 10_000 + n, f"Shares, row {n}", "reduce", {**base, "giver": who(row["giver"]), "shares": shares, "nos": nos}))
        except ValueError as x:
            bad.append(f"Shares, row {n}: {x}")
    for n, row in got["Directors"]:
        try:
            i, on, until = who(row["who"]), need(sh.day(row["on"]), "From"), sh.day(row["until"])
            plan.append((on, 30_000 + n, f"Directors, row {n}", "director_in", {"who": i, "post": need(sh.text(row["post"]), "the post")}))
            if until:
                if until < on:
                    raise ValueError("Until is before From")
                plan.append((until, 20_000 + n, f"Directors, row {n}", "director_out", {"who": i, "reason": sh.text(row["reason"])}))
        except ValueError as x:
            bad.append(f"Directors, row {n}: {x}")
    if not plan and not bad:
        bad.append("The sheet is empty")
    made: list[RocEvent] = []
    at = datetime.now(timezone.utc)
    if not bad:
        s = rc.State()
        ended: set[str] = set()
        for pos, (on, _, where, kind, data) in enumerate(sorted(plan, key=lambda x: (x[0], x[1])), 1):
            try:
                if kind == "director_out" and where in ended:
                    continue
                full = rc.complete(s, s, kind, _typed(ctx, c, r, EventIn(kind=kind, on=on, data=data)))
                e = RocEvent(firm_id=c.firm_id, client_id=c.id, kind=kind, on=on, data=full, source="upload", pos=pos, created_by=ctx.user.id, confirmed_by=ctx.user.name, confirmed_at=at)
                ctx.db.add(e)
                ctx.db.flush()
                rc.apply(s, e)
                made.append(e)
            except (rc.Bad, ValidationError) as x:
                bad.append(f"{where}: {x if isinstance(x, rc.Bad) else _words(x)}")
                break  # what follows stands on this one
            except HTTPException as x:
                bad.append(f"{where}: {x.detail}")
                break
        if not bad and c.entity_type == "opc" and len({x.who for x in s.lots}) > 1:
            bad.append("An OPC has only one member")
    if bad:
        ctx.db.rollback()
        raise HTTPException(400, "Nothing was saved. " + " · ".join(bad[:15]) + (f" · and {len(bad) - 15} more" if len(bad) > 15 else ""))
    for n, e in enumerate(kept, len(made) + 1):
        e.pos = n
    _folios(ctx, c, [i for e in made for i in _takers(e.kind, e.data)])
    _log(ctx, "upload", c, "client", c.id, entries=len(made), replaced=len(gone), people=len(got["People"]))
    return {"entries": len(made), "people": len(got["People"]), "replaced": len(gone)}


# ---- registers, certificates, lists ------------------------------------------------------------------------------------------------------------
def _signs(r: RocCompany) -> str:
    return ", ".join(x for x in (r.data.get("signs_name"), r.data.get("signs_as")) if x)


def _register(ctx: Ctx, c: Client, key: str, kind: str, on: date) -> tuple[bytes, str]:
    r, events, people = _company(ctx, c), _events(ctx, c.id), _people(ctx, c.id)
    if key not in rg.REGISTERS or (rg.REGISTERS[key][3] == "llp") != (c.entity_type == rc.LLP):
        raise HTTPException(404, "Register not found")
    s = _replay(c, _sure(events), on)
    for x in s.sbos:
        x["entered"] = next(e.confirmed_at.date() for e in events if e.id == x["event"])
    srn = {k: ", ".join(v for v in (d["srn"], rc.dmy(d["on"])) if v) for k, d in _done(ctx, c.id).items()}
    made, extra, head = rg.pages(s, key, people, srn), rg.struck(events, key, _names(people)), _head(c, r, s)
    data = rg.pdf(head, key, made, extra, on, _signs(r)) if kind == "pdf" else rg.xlsx(head, key, made, extra, on)
    return data, f"{rg.TITLE[key]} {c.name}.{kind}"


def _day(on: date | None) -> date:
    if on and on > date.today():
        raise HTTPException(400, "Choose a day up to today")
    return on or date.today()


@router.get("/clients/{cid}/registers/{key}.{kind}")
def register(cid: int, key: str, kind: Literal["pdf", "xlsx"], on: date | None = None, ctx: Ctx = Depends(current_ctx)):
    c, on = _client(ctx, cid), _day(on)
    if key == "all":
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
            for k, v in rg.REGISTERS.items():
                if (v[3] == "llp") == (c.entity_type == rc.LLP):
                    data, name = _register(ctx, c, k, kind, on)
                    z.writestr(name.replace("/", " "), data)
        _log(ctx, "register_download", c, "client", c.id, register="all", on=on)
        return _file(b.getvalue(), f"Statutory registers {c.name}.zip", "application/zip")
    data, name = _register(ctx, c, key, kind, on)
    _log(ctx, "register_download", c, "client", c.id, register=key, on=on)
    return _file(data, name, PDF) if kind == "pdf" else _file(data, name)


def _list(ctx: Ctx, c: Client, what: str, on: date) -> tuple[str, rg.T, rc.State, RocCompany]:
    r, people = _company(ctx, c), _people(ctx, c.id)
    s = _replay(c, _sure(_events(ctx, c.id)), on)
    if what == "holders":
        rows = [[x[0], x[1], x[2], x[3], x[4], rc.inr(x[5]), f"{x[6]:.2f}%"] for x in rg.holders(s, people)]
        return "List of shareholders", rg.T("", ["Folio", "Name", "Class", "Certificate", "Share numbers", "Shares", "Holding"], rows), s, r
    if what == "directors":
        return "List of directors and key managers", rg.T("", ["Name", "DIN", "Post", "From"], [[people[d["who"]]["name"], people[d["who"]]["din"], d["post"], rc.dmy(d["from"])] for d in s.sitting()]), s, r
    if what == "partners":
        return "List of partners", rg.T("", ["Folio", "Name", "DPIN", "Designated", "Contribution ₹", "Profit share"], [[people[i]["folio"] or "", people[i]["name"], people[i]["din"], "Yes" if x["designated"] else "No", rc.inr(x["contribution"]), f"{rc.inr(x['share'])}%"] for i, x in s.now_partners().items()]), s, r
    raise HTTPException(404, "List not found")


@router.get("/clients/{cid}/lists/{what}")
def see_list(cid: int, what: str, on: date | None = None, ctx: Ctx = Depends(current_ctx)):
    c, on = _client(ctx, cid), _day(on)
    _, t, s, _ = _list(ctx, c, what, on)
    return {"on": on, "heads": t.heads, "rows": t.rows, "total": rc.inr(sum(x.b - x.a + 1 for x in s.lots)) if what == "holders" else None, "who": [x[7] for x in rg.holders(s, _people(ctx, c.id))] if what == "holders" else []}


@router.get("/clients/{cid}/lists/{what}/file.{kind}")
def list_file(cid: int, what: str, kind: Literal["pdf", "xlsx"], on: date | None = None, ctx: Ctx = Depends(current_ctx)):
    c, on = _client(ctx, cid), _day(on)
    title, t, s, r = _list(ctx, c, what, on)
    _log(ctx, "list_download", c, "client", c.id, what=what, on=on)
    name = f"{title} {c.name} {rc.dmy(on)}.{kind}"
    return _file(rg.extract(_head(c, r, s), title, t, on, _signs(r)), name, PDF) if kind == "pdf" else _file(plain_sheet(title[:31], t.heads, t.rows), name)


@router.get("/clients/{cid}/certificate.pdf")
def certificate(cid: int, cls: str, no: str, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid)
    r, people = _company(ctx, c), _people(ctx, c.id)
    s = _replay(c, _sure(_events(ctx, c.id)))
    x = next((x for x in s.certs if x["cls"] == cls and x["no"] == no), None)
    if x is None:
        raise HTTPException(404, "Certificate not found")
    if x["ended"]:
        raise HTTPException(409, "This certificate is cancelled")
    paid = {y.paid for y in s.lots if y.cls == cls and y.cert == no}
    if len(paid) != 1:
        raise HTTPException(409, "The shares on this certificate have different amounts paid up, so it can't be printed as one")
    _log(ctx, "certificate_download", c, "client", c.id, certificate=no)
    return _file(rg.certificate(_head(c, r, s), x, people[x["who"]], s.classes[cls]["face"], paid.pop(), logo.of(c)), f"Share certificate {no} {c.name}.pdf", PDF)


# ---- what is due ------------------------------------------------------------------------------------------------------------------------------
class DoneIn(BaseModel):
    key: str = Field(max_length=40)
    on: date
    srn: str = Field("", max_length=30)


@router.put("/clients/{cid}/done")
def mark_done(cid: int, body: DoneIn, ctx: Ctx = Depends(current_ctx)):
    c = _client(ctx, cid, "prepare", lock=True)
    r, events = _company(ctx, c), _events(ctx, c.id)
    ds = du.dues(_replay(c, _sure(events)), events, c.entity_type, c.small_company, date.fromisoformat(r.data["incorporated"]), {}, _rules(ctx, c.firm_id), date.today())
    d = next((d for d in ds if d["key"] == body.key), None)
    if d is None or d["rule"] in ("entry", "agm"):
        raise HTTPException(404, "This is not in the list any more. Open the page again.")
    if body.on > date.today():
        raise HTTPException(400, "The date is in the future")
    srn = body.srn.strip().upper()
    if not srn and d["rule"] != "certs":
        raise HTTPException(400, "Type the SRN of the filing")
    x = ctx.db.scalar(select(RocDone).where(RocDone.client_id == c.id, RocDone.key == body.key))
    if x is not None:
        _super(ctx)
    else:
        x = RocDone(firm_id=c.firm_id, client_id=c.id, key=body.key)
        ctx.db.add(x)
    x.on, x.srn, x.by = body.on, srn or None, ctx.user.name
    _log(ctx, "done", c, "client", c.id, key=body.key, srn=srn, on=body.on)
    return {"ok": True}


@router.delete("/clients/{cid}/done/{key}")
def undo_done(cid: int, key: str, ctx: Ctx = Depends(current_ctx)):
    """Done is done. A mark made by mistake is taken away by a Super Admin."""
    c = _client(ctx, cid, "prepare")
    _super(ctx)
    ctx.db.execute(delete(RocDone).where(RocDone.client_id == c.id, RocDone.key == key))
    _log(ctx, "undone", c, "client", c.id, key=key)
    return {"ok": True}


# ---- forms and rules ----------------------------------------------------------------------------------------------------------------------------
@router.get("/rules")
def rules(ctx: Ctx = Depends(current_ctx)):
    mine = _rules(ctx, ctx.firm_id) if ctx.firm_id else {}
    later, this = du.last_dates(mine), du.fy_of(date.today())
    return {"forms": [{"key": k, "form": v[0], "what": v[1], "who": v[2], "when": v[3], "law": v[4], "later": [{"fy": y, **x} for y, x in sorted(later.get(k, {}).items(), reverse=True)] if k in du.YEARLY else None} for k, v in du.FORMS.items()],
            "checked": mine.get("checked") or du.CHECKED, "years": [du.fy(y) for y in range(this, du.FIRST_FY - 1, -1)], "can_change": ctx.is_firm_admin}


class LaterIn(BaseModel):
    fy: str = Field(pattern=r"^20\d\d-\d\d$")
    on: date | None = None  # none takes the firm's own date away
    source: str = Field("", max_length=300)


def _rule(ctx: Ctx, key: str, data: dict) -> None:
    r = ctx.db.scalar(select(RocRule).where(RocRule.firm_id == ctx.firm_id, RocRule.key == key).with_for_update())
    if r is None:
        r = RocRule(firm_id=ctx.firm_id, key=key)
        ctx.db.add(r)
    was, r.data, r.updated_by, r.updated_at = r.data, data, ctx.user.name, datetime.now(timezone.utc)
    audit(ctx.db, ctx.user, "roc.rule", "roc_rule", key, before=was, after=data)


@router.put("/rules/{key}")
def put_rule(key: str, body: LaterIn, ctx: Ctx = Depends(require_firm_admin)):
    if key not in du.YEARLY or ctx.firm_id is None:
        raise HTTPException(404, "Form not found")
    later = dict((_rules(ctx, ctx.firm_id).get(key) or {}).get("later") or {})
    later.pop(body.fy, None)
    if body.on:
        if not body.source.strip():
            raise HTTPException(400, "Type the circular or notification this date comes from")
        later[body.fy] = {"on": body.on.isoformat(), "source": " ".join(body.source.split())}
    _rule(ctx, key, {"later": later})
    return {"ok": True}


@router.post("/rules/checked")
def checked(ctx: Ctx = Depends(require_firm_admin)):
    if ctx.firm_id is None:
        raise HTTPException(404, "No firm")
    _rule(ctx, "checked", {"on": date.today().isoformat(), "by": ctx.user.name})
    return {"ok": True}
