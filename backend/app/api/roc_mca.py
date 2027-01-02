"""ROC > Company record > Details from MCA. What was fetched or pasted is put beside the record; only what the person ticks goes in.
Directors and charges go into the record at once when the person may approve, and wait as drafts otherwise. No client is ever made here."""

import re
from datetime import date, datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import delete, select

from app.api import roc as base
from app.api.payroll import _upload
from app.core.audit import audit
from app.core.crypto import decrypt, encrypt
from app.core.deps import FILE_MODULES, Ctx, current_ctx, has_permission, require_firm_admin
from app.models import Client, RocCompany, RocEvent, RocPerson, RocRule
from app.roc import mca
from app.roc import record as rc

router = APIRouter(prefix="/api/roc", tags=["roc"])
Site = Literal["data_gov", "verizol"]  # the firm's own keys, encrypted. They are never sent back
SITES = {"data_gov": "data.gov.in", "verizol": "Verizol"}
ROWS = {"cin": "CIN or LLPIN", "type": "Type", "incorporated": "Date of incorporation", "roc": "ROC", "office": "Registered office", "email": "Email"}
FACTS = ("status", "class", "category", "authorised", "paid_up", "listed", "industry", "agm_on", "balance_on", "source", "as_on")  # kept with the record as what MCA had
TYPES = {"private_company": "Private company", "opc": "One person company (OPC)", "llp": "LLP"}
OLD = 90  # days after which a copy of Verizol is called old
TOWN = {"bangalore": "bengaluru", "gurgaon": "gurugram", "mysore": "mysuru"}


# ---- the firm's key --------------------------------------------------------------------------------------------------------------
def _rule(ctx: Ctx, firm_id: int | None, site: str) -> RocRule | None:
    return ctx.db.scalar(select(RocRule).where(RocRule.firm_id == firm_id, RocRule.key == site))


@router.get("/mca/key")
def key(ctx: Ctx = Depends(current_ctx)):
    def one(site: str) -> dict:
        r = _rule(ctx, ctx.firm_id, site)
        return {"set": r is not None, "by": r and r.updated_by, "at": r and r.updated_at}
    return {"can_change": ctx.is_firm_admin and ctx.firm_id is not None, **{site: one(site) for site in SITES}}


class KeyIn(BaseModel):
    key: str = Field(max_length=200)


@router.put("/mca/key/{site}")
def put_key(site: Site, body: KeyIn, ctx: Ctx = Depends(require_firm_admin)):
    """Tried once before it is kept, so that a wrong one is seen now and not by staff later."""
    new = "".join(body.key.split())
    if ctx.firm_id is None:
        raise HTTPException(404, "No firm")
    name = SITES[site]
    if not re.fullmatch(r"[A-Za-z0-9]{20,120}" if site == "data_gov" else r"vz_(live|test)_[A-Za-z0-9_-]{8,120}", new):
        raise HTTPException(400, f"This does not look like a key of {name}. " + ("Copy it again from your account page there." if site == "data_gov" else "It starts with vz_live_. Copy it again from there."))
    said = ""
    try:
        mca.fetch(new, mca.TEST) if site == "data_gov" else mca.try_verizol(new)
    except mca.Bad as x:
        if "does not accept" in str(x):
            raise HTTPException(400, f"{name} does not accept this key. Copy it again from there.") from x
        said = f"The key is saved, but it could not be tried: {x}"
    r = _rule(ctx, ctx.firm_id, site)
    if r is None:
        r = RocRule(firm_id=ctx.firm_id, key=site)
        ctx.db.add(r)
    r.data, r.updated_by, r.updated_at = {"key": encrypt(new)}, ctx.user.name, datetime.now(timezone.utc)
    audit(ctx.db, ctx.user, "roc.mca_key", "roc_rule", site, after={"key": "changed"})
    return {"ok": True, "said": said}


@router.delete("/mca/key/{site}")
def drop_key(site: Site, ctx: Ctx = Depends(require_firm_admin)):
    ctx.db.execute(delete(RocRule).where(RocRule.firm_id == ctx.firm_id, RocRule.key == site))
    audit(ctx.db, ctx.user, "roc.mca_key", "roc_rule", site, after={"key": "removed"})
    return {"ok": True}


# ---- beside the record -----------------------------------------------------------------------------------------------------------
def _town(t: str) -> str:
    k = base._plain(t)
    for old, new in TOWN.items():
        k = k.replace(old, new)
    return k


def _beside(ctx: Ctx, c: Client, f: dict) -> dict:
    """What MCA has next to what the record has, and what of it can be brought in."""
    r = ctx.db.scalar(select(RocCompany).where(RocCompany.client_id == c.id))
    begun = r is not None and c.entity_type in base.TYPES
    events = [e for e in base._events(ctx, c.id) if e.cancelled_at is None] if begun else []
    people = base._people(ctx, c.id)
    s = base._replay(c, base._sure(events))
    hint = base._suggest(c)
    mine = {"type": c.entity_type or "", **{k: (r.data.get(k, "") if begun else hint.get(k) or "") for k in ("cin", "incorporated", "roc", "office", "email")}}
    if begun and s.offices:
        mine["office"] = base._office(r, s)
    rows = []
    for k, label in ROWS.items():
        if not f[k] or (k == "type" and f[k] not in TYPES):
            continue
        same = _town(mine[k]) == _town(f[k])
        why = "The office has moved since the start. If this is a new move, record it as a change." if k == "office" and begun and s.offices and not same else ""
        show = (lambda v, k=k: TYPES.get(v, v) if k == "type" else v)
        rows.append({"key": k, "label": label, "mine": mine[k] and show(mine[k]), "theirs": show(f[k]), "value": f[k], "same": same, "why": why, "tick": not same and not why and (not mine[k] or not begun)})
    notes, directors, charges = [], None, None
    other = ctx.db.scalar(select(Client.name).join(RocCompany, RocCompany.client_id == Client.id).where(Client.firm_id == c.firm_id, Client.id != c.id, RocCompany.data["cin"].as_string() == f["cin"])) if f["cin"] else None
    if other and ctx.is_firm_admin:
        notes.append(f"{other} has the same number in its record")
    if begun and c.entity_type != rc.LLP:
        have, paid = sum((x["face"] * x["shares"] for x in s.classes.values()), rc.D(0)), s.paid_up()
        for k, v, label in (("authorised", have, "Authorised capital"), ("paid_up", paid, "Paid up capital")):
            if f[k] and v and rc.D(f[k]) != v:
                notes.append(f"{label} is ₹{rc.inr(f[k])} at MCA and ₹{rc.inr(v)} in the record")
    start = date.fromisoformat(f["incorporated"] or mine["incorporated"] or "1850-01-01")
    if f["directors"] is not None:
        directors = [_director(x, events, people, s, start) for x in f["directors"]]
        if "people_on" in f:  # from Verizol
            on = f["people_on"] and date.fromisoformat(f["people_on"])
            copy = f"Verizol's copy of this number is of {rc.dmy(on)}" if on else "Verizol gives no date of its copy"
            if not directors:
                notes.append(f"Verizol has no directors or partners of this number. {copy}. To bring them in, copy MCA's own page")
            elif not on or (date.today() - on).days > OLD:
                notes.append(f"{copy}. Directors or partners may have changed after that")
            if f["more"]:
                notes.append(f"{f['more']} more partners are not in this list")
        there = {x["person"] for x in directors}
        notes += [f"{people[d['who']]['name']} is a director in the record, and not in this list" for d in s.sitting() if directors and d["who"] not in there]
    if f["charges"] is not None:
        charges = [_charge(x, events, s, start) for x in f["charges"]]
    capital = None
    if f["authorised"] and rc.D(f["authorised"]) > 0 and f["type"] not in ("llp", "public") and not (begun and c.entity_type == rc.LLP) and not any(e.kind == "capital" for e in events):
        capital = {"amount": f["authorised"], "on": start.isoformat() if f["incorporated"] or mine["incorporated"] else ""}
    return {"capital": capital, "found": {**f, "directors": directors, "charges": charges}, "started": begun, "rows": rows, "same_name": not f["name"] or mca.same_name(f["name"], c.name), "client": c.name, "notes": notes, "llp": f["type"] == "llp" or (begun and c.entity_type == rc.LLP),
            "refused": "This is a public company. The company record here is for private companies, OPCs and LLPs." if f["type"] == "public" else "", "confirm": not f["cin"], "may": _may(ctx, c.id)}


def _known(people: dict[int, dict], din: str, pan: str, name: str) -> int | None:
    by = [i for i, p in people.items() if (din and p["din"] == din) or (pan and p["pan"] == pan)]
    return by[0] if by else next((i for i, p in people.items() if base._plain(p["name"]) == base._plain(name) and not (din and p["din"])), None)


def _early(on: str, start: date, what: str) -> str:
    if not on:
        return f"There is no date of {what}. Record it as a change."
    d = date.fromisoformat(on)
    return "The date is before the incorporation" if d < start else "The date is in the future" if d > date.today() else ""


def _director(x: dict, events: list[RocEvent], people: dict[int, dict], s: rc.State, start: date) -> dict:
    who = _known(people, x["din"], x["pan"], x["name"])
    joined = [e for e in events if e.kind == "director_in" and e.data.get("who") == who and who]
    sits = who in {d["who"] for d in s.sitting()}
    left = x["to"] and sits and not any(e.kind == "director_out" and e.data.get("who") == who and e.confirmed_at is None for e in events)
    state = "left" if left else "in" if joined else "new"
    why = ""
    if state == "left":
        why = _early(x["to"], start, "leaving")
    elif state == "new":
        d = x["from"] and date.fromisoformat(x["from"])
        why = "No date was given." if not d else f"The date given is {rc.dmy(d)}, {'before the incorporation' if d < start else 'in the future'}." if not start <= d <= date.today() else ""
        why = " ".join(w for w in (why, "" if x["post"] else "No designation was given.") if w)
    return {**x, "person": who, "state": state, "why": why, "tick": state == "left" or (state == "new" and not x["to"])}


def _charge(x: dict, events: list[RocEvent], s: rc.State, start: date) -> dict:
    def is_it(d: dict, on: Any) -> bool:
        return d["charge_id"] == x["charge_id"] if d.get("charge_id") and x["charge_id"] else base._plain(d["holder"]) == base._plain(x["holder"]) and str(on) == x["on"]
    made = next((e for e in events if e.kind == "charge" and is_it(e.data, e.on)), None)
    paid = x["paid"] and made and not any(e.kind == "charge_paid" and e.data.get("charge") == made.id for e in events)
    state = "paid" if paid else "in" if made else "new"
    note = f"MCA shows a change on {rc.dmy(date.fromisoformat(x['changed']))}. Record it from Form CHG-1, the amount may be the one after it." if x["changed"] else f"MCA's page has one more date, {rc.dmy(date.fromisoformat(x['other']))}. See whether the charge was changed or paid off." if x["other"] else ""
    return {**x, "event": made and made.id, "state": state, "note": note, "why": "" if state == "in" else _early(x["paid"], start, "satisfaction") if paid else _early(x["on"], start, "creation") or ("MCA's page gives no amount. Record it as a change." if not x["amount"] else ""), "tick": state == "paid" or (state == "new" and not x["paid"])}


def _mine(ctx: Ctx, cid: int) -> Client:
    return base._client(ctx, cid, "prepare")


class AskIn(BaseModel):
    no: str = Field(max_length=60)


@router.post("/clients/{cid}/mca/fetch")
def fetch(cid: int, body: AskIn, ctx: Ctx = Depends(current_ctx)):
    c = _mine(ctx, cid)
    try:
        no = mca.number(body.no)
        keys = {site: r for site in SITES if (r := _rule(ctx, c.firm_id, site))}
        if not keys:
            raise HTTPException(409, "No key is typed yet. A Super Admin types it once under ROC, Forms and rules, MCA data.")
        got, said = {}, {}
        for site, ask in (("data_gov", mca.fetch), ("verizol", mca.verizol)):
            if site in keys:
                try:
                    got[site] = ask(_open(keys, site), no)
                except mca.Bad as x:
                    said[site] = str(x)
        if not got:
            raise mca.Bad(" ".join(said.values()))
        # the open data is the newer copy, so the details are from there and only the people from Verizol
        f = got["verizol"] | {k: v for k, v in got["data_gov"].items() if v} if len(got) == 2 else next(iter(got.values()))
        d = _beside(ctx, c, f)
        return {**d, "notes": [f"{x} So {'there are no directors here' if site == 'verizol' else 'the details are from Verizol too'}." for site, x in said.items()] + d["notes"]}
    except mca.Bad as x:
        raise HTTPException(400, str(x)) from x


def _open(keys: dict[str, RocRule], site: str) -> str:
    try:
        return decrypt(keys[site].data["key"])
    except ValueError as x:
        raise mca.Bad(f"The firm's key for {SITES[site]} can't be read any more. A Super Admin types it again under ROC, Forms and rules, MCA data.") from x


class PageIn(BaseModel):
    text: str = Field(max_length=300_000)


@router.post("/clients/{cid}/mca/page")
def page(cid: int, body: PageIn, ctx: Ctx = Depends(current_ctx)):
    """MCA's own master data page, pasted."""
    c = _mine(ctx, cid)
    try:
        return _beside(ctx, c, mca.read(body.text))
    except mca.Bad as x:
        raise HTTPException(400, str(x)) from x


@router.post("/clients/{cid}/mca/file")
async def page_file(cid: int, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    c = _mine(ctx, cid)
    try:
        return _beside(ctx, c, mca.read(mca.rows_of(await _upload(file))))
    except mca.Bad as x:
        raise HTTPException(400, str(x)) from x


# ---- what was ticked goes in ---------------------------------------------------------------------------------------------------------
class TakeDirector(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    din: str = Field("", pattern=r"^(\d{8})?$")
    pan: str = Field("", pattern=r"^([A-Z]{5}\d{4}[A-Z])?$")
    post: str = Field("", max_length=80)
    from_: date | None = Field(None, alias="from")
    to: date | None = None


class TakeCharge(BaseModel):
    charge_id: str = Field("", max_length=30)
    holder: str = Field(min_length=1, max_length=600)
    address: str = Field("", max_length=600)
    amount: rc.Money
    on: date
    paid: date | None = None


class TakeCapital(BaseModel):
    """MCA has the amount only. The class and the face value are said by the person."""
    amount: rc.Money = Field(gt=0)
    cls: str = Field(min_length=1, max_length=60)
    face: rc.Money = Field(gt=0)
    on: date


class TakeIn(BaseModel):
    name: str = Field("", max_length=300)  # as MCA has it
    sure: bool = False  # the person says it is the same company, though the name differs
    details: dict[str, str] = {}
    facts: dict[str, str] = {}
    capital: TakeCapital | None = None
    directors: list[TakeDirector] = Field([], max_length=200)
    charges: list[TakeCharge] = Field([], max_length=300)


@router.post("/clients/{cid}/mca/take")
def take(cid: int, body: TakeIn, ctx: Ctx = Depends(current_ctx)):
    c = base._client(ctx, cid, "prepare", lock=True)
    if body.name and not body.sure and not mca.same_name(body.name, c.name):
        raise HTTPException(409, f"MCA has this number as {body.name}, and the client is {c.name}. Say that it is the same company first.")
    r = ctx.db.scalar(select(RocCompany).where(RocCompany.client_id == c.id))
    begun = r is not None and c.entity_type in base.TYPES
    new = {k: " ".join(v.split()) for k, v in body.details.items() if k in ROWS}
    if new or not begun:
        was = {"type": c.entity_type, "small": c.small_company, **{k: v for k, v in (r.data if begun else base._suggest(c)).items() if k in rc.COMPANY}}
        if begun and "office" in new and base._replay(c, base._sure(base._events(ctx, c.id))).offices:
            raise HTTPException(409, "The office has moved since the start. Record the move as a change.")
        try:
            v = base.StartIn(**{**was, **new})
        except ValidationError as x:
            miss = {str(e["loc"][0]) for e in x.errors()}
            raise HTTPException(400, "MCA's details have no date of incorporation or type. Type the details yourself to start." if miss & {"incorporated", "type"} else "These details can't be used. Type them yourself.") from x
        base.save_record(cid, v, ctx)
        ctx.db.flush()
    r = base._company(ctx, c)
    if body.facts:
        facts = {k: str(v)[:300] for k, v in body.facts.items() if k in FACTS and v}
        r.data = {**r.data, "mca": {**facts, "name": body.name, "at": date.today().isoformat(), "by": ctx.user.name}}
    added = put = 0
    if (k := body.capital) and c.entity_type != rc.LLP:
        if any(e.kind == "capital" and e.cancelled_at is None for e in base._events(ctx, c.id)):
            raise HTTPException(409, "The authorised capital is in the record already. Record the change.")
        if k.amount % k.face:
            raise HTTPException(400, f"₹{rc.inr(k.amount)} can't be divided into shares of ₹{rc.inr(k.face)}. See the face value, or record the capital yourself when there is more than one class.")
        put += _put(ctx, c, r, "capital", k.on, {"rows": [{"cls": k.cls, "face": str(k.face), "shares": int(k.amount / k.face)}]})
    for d in body.directors:
        who, made = _person(ctx, c, d)
        added += made
        if c.entity_type == rc.LLP:
            continue  # an LLP's partners are recorded with their contribution, which MCA does not show
        events = [e for e in base._events(ctx, c.id) if e.cancelled_at is None]
        if not any(e.kind == "director_in" and e.data.get("who") == who for e in events):
            if d.from_ is None or not d.post:
                raise HTTPException(400, f"The date or the designation of {d.name} is missing. Type it first.")
            put += _put(ctx, c, r, "director_in", d.from_, {"who": who, "post": d.post})
        if d.to and not any(e.kind == "director_out" and e.data.get("who") == who for e in events):
            put += _put(ctx, c, r, "director_out", d.to, {"who": who})
    for x in body.charges:
        row = {"charge_id": x.charge_id, "holder": x.holder, "on": x.on.isoformat(), "paid": x.paid and x.paid.isoformat(), "changed": "", "other": "", "amount": str(x.amount)}
        events = [e for e in base._events(ctx, c.id) if e.cancelled_at is None]
        at = _charge(row, events, rc.State(), x.on)["event"]
        if at is None:
            _put(ctx, c, r, "charge", x.on, {"holder": x.holder, "holder_address": x.address, "charge_id": x.charge_id, "amount": x.amount})
            put += 1
            at = max(e.id for e in base._events(ctx, c.id))
        if x.paid and not any(e.kind == "charge_paid" and e.data.get("charge") == at for e in events):
            put += _put(ctx, c, r, "charge_paid", x.paid, {"charge": at})
    may = _may(ctx, c.id)
    base._log(ctx, "mca_take", c, "client", c.id, details=sorted(new), people=added, entries=put, confirmed=may, source=body.facts.get("source", ""))
    return {"started": not begun, "details": len(new), "people": added, "drafts": 0 if may else put, "recorded": put if may else 0}


def _person(ctx: Ctx, c: Client, d: TakeDirector) -> tuple[int, int]:
    """The person of the list, or a new one. A number that the record lacks is added; nothing else of a person changes."""
    i = _known(base._people(ctx, c.id), d.din, d.pan, d.name)
    if i is not None:
        p = ctx.db.get(RocPerson, i)
        if d.din and not (p.data or {}).get("din"):
            p.data = {**(p.data or {}), "din": d.din}
            base._log(ctx, "person", c, "roc_person", p.id, din=d.din)
        if d.pan and not p.pan:
            p.pan = encrypt(d.pan)
        ctx.db.flush()
        return i, 0
    p = RocPerson(firm_id=c.firm_id, client_id=c.id)
    base._fill(ctx, c, p, base.PersonIn(name=d.name, din=d.din, pan=d.pan))
    ctx.db.add(p)
    ctx.db.flush()
    base._log(ctx, "person_add", c, "roc_person", p.id, name=p.name)
    return p.id, 1


def _may(ctx: Ctx, cid: int) -> bool:
    return any(has_permission(ctx, cid, m, "approve") for m in FILE_MODULES)


def _put(ctx: Ctx, c: Client, r: RocCompany, kind: str, on: date, data: dict) -> int:
    """Into the record at once, when the one who ticked it may approve. Else it waits for someone who may."""
    ctx.db.flush()
    full = base._typed(ctx, c, r, base.EventIn(kind=kind, on=on, data=data))
    e = RocEvent(firm_id=c.firm_id, client_id=c.id, kind=kind, on=on, data=full, source="mca", created_by=ctx.user.id)
    ctx.db.add(e)
    ctx.db.flush()
    base._log(ctx, "draft", c, "roc_event", e.id, kind=kind, on=on)
    if _may(ctx, c.id):
        base.confirm(e.id, ctx)
        ctx.db.flush()
    return 1
