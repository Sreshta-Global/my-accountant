"""ROC > Resolutions: every resolution of every company, and the standard ones to make them from. Appointments, Directors who leave, share transfers and the business of an AGM
are made on their own pages and listed here too."""

import io
import re
import zipfile
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from openpyxl import load_workbook
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import delete, select

from app.api import roc as base
from app.api import roc_appoint as ap
from app.api import roc_edit as ed
from app.api import roc_year as ry
from app.api.payroll import _file
from app.core import logo
from app.core.deps import FILE_MODULES, Ctx, current_ctx, has_permission, require_firm_admin
from app.models import Client, RocEvent, RocMeeting, RocRule, RocWork
from app.payroll.sheets import _money, _text, plain_sheet
from app.portal import files as store
from app.roc import due as du
from app.roc import paper as pp
from app.roc import passing as pz
from app.roc import record as rc
from app.roc import standard as sd
from app.roc import yearly as yr

router = APIRouter(prefix="/api/roc", tags=["roc"])
LINK = {"transfer": "/roc/compliances/transfer/", "appoint": "/roc/compliances/appointment/", "leave": "/roc/compliances/leaving/", "place": "/roc/compliances/placement/", "call": "/roc/compliances/forfeiture/"}
FROM = {"transfer": "Share transfer", "appoint": "Appointment of directors", "leave": "Retirement of directors", "place": "Private placement", "call": "Forfeiture of shares"}


def _one(ctx: Ctx, wid: int, action: str = "view") -> tuple[RocWork, Client, yr.File, pz.Case]:
    return ap._one(ctx, wid, action, "pass")


def _kept(ctx: Ctx, cid: int, wid: int) -> dict[str, list[dict]]:
    return ap._kept(ctx, cid, wid, "pass")


def _firm_words(ctx: Ctx, firm_id: int | None) -> dict:
    return (base._rules(ctx, firm_id).get("words") or {}) if firm_id else {}


# ---- the list ---------------------------------------------------------------------------------------------------------------------------------------
def _others(f: yr.File, c: Client, works: dict[int, RocWork], signed: set[int], today: date) -> list[dict]:
    """Resolutions made on other pages: one line for each work, and one for the other business of a meeting."""
    out = []
    for m in f.meetings:
        if not m["id"]:
            continue
        who, how = ("board", "Meeting") if m["type"] == "Board" else ("members", m["type"])
        say = "Passed" if m["held"] else "On the agenda"
        line = lambda title, sub, to, lost=False, m=m, who=who, how=how, say=say: {"id": None, "client": c.id, "name": c.name, "who": who, "title": title, "sub": sub, "how": how, "on": m["on"], "text": "Not passed" if lost and m["held"] else say, "by": None, "late": False, "open": not m["held"], "passed": m["held"] and not lost, "locked": m["id"] in signed, "to": to, "count": 1, "draft": not m["held"]}  # noqa: E731
        rest = []
        for y in m["items"]:
            w = works.get(y.get("work") or 0)
            if w and w.kind in LINK:
                if ry.decides(w.kind, y["key"]):
                    out.append(line(yr.told(f, m, y)["title"], f"From {FROM[w.kind]}", f"{LINK[w.kind]}{w.id}", y["result"] == "lost"))
            elif not (y["key"].startswith("pass") and y.get("work")) and y["key"] not in yr.WORKS:
                x = yr.told(f, m, y)
                if x["resolution"].strip() and y["result"] != "lost":
                    rest.append(x["title"])
        if rest:
            out.append({**line(rest[0] + (f", and {len(rest) - 1} more" if len(rest) > 1 else ""), "From Annual filing" if m["fy"] else "Typed in the meeting", f"/roc/compliances/meeting/{m['id']}"), "count": len(rest)})
    return out


@router.get("/resolutions")
def resolutions(ctx: Ctx = Depends(current_ctx)):
    """Every resolution the person may see, those with something to do first."""
    rows = [r for r in base._all(ctx)[0] if r["type"] == "private_company"]
    ids, out, sign, this = [r["id"] for r in rows] or [0], [], 0, du.fy_of(date.today())
    works: dict[int, dict[int, RocWork]] = {}
    for w in ctx.db.scalars(select(RocWork).where(RocWork.client_id.in_(ids)).order_by(RocWork.id)):
        works.setdefault(w.client_id, {})[w.id] = w
    have = set(works) | set(ctx.db.scalars(select(RocMeeting.client_id).where(RocMeeting.client_id.in_(ids)).distinct()))
    for cid in have:
        c, f, events = ap._open(ctx, cid)
        kept, mine = ry._kept(ctx, cid), works.get(cid, {})
        signed = {int(k.split(":")[1]) for k in kept if k.startswith("meeting:")}
        sign += sum(bool(m["id"] and m["held"] and m["id"] not in signed) for m in f.meetings)
        out += _others(f, c, mine, signed, f.today)
        sets: dict[int, list[dict]] = {}
        for w in (w for w in mine.values() if w.kind == "pass"):
            k = ry._seat(ctx, c, f, events, w)
            files = {y: kept.get(f"w{w.id}:{y}", []) for y in pz.KEPT}
            m = k.general if k.main == "general" else k.board if k.main == "board" else None
            done = ry.over(k, files)
            how = {"meeting": m["type"] if m and m["type"] != "Board" else "Meeting" if k.main != "own" or k.x.who != "preference" else "Their own meeting", "circulation": "Circulation", "consent": "In writing"}[k.x.how]
            x = {"id": w.id, "client": c.id, "name": c.name, "who": k.x.who, "title": "In your own words, no title yet" if k.title.startswith("[") else k.title, "sub": "Special resolution" if k.asks == "special" else f"No. {k.circ.no}" if k.circular and k.circ.no else k.x.cls if k.x.who == "preference" else "", "how": how, "on": k.begins or (k.circ.sent_on if k.circular else None), **pz.state(k, files), "passed": k.done(k.main) == "passed", "draft": not k.done(k.main), "locked": done, "to": f"/roc/resolutions/{w.id}", "count": 1,
                 "file": any(not d["done"] for d in k.filed.values()), "delete": ry.stand(ctx, c.id, done, ry.recorded(k, files))}
            if m and m["id"]:
                sets.setdefault(m["id"], []).append(x)
            out.append(x)
        for mid, xs in sets.items():
            if len(xs) > 3:  # a first Board meeting is one line, and not twelve
                out = [x for x in out if x not in xs]
                lead = min(xs, key=lambda x: (not x["open"], x["by"] or date.max))
                out.append({**lead, "id": None, "title": "First Board meeting after incorporation" if any(works[cid][x["id"]].data["res"]["key"] in ("certificate", "first_directors") for x in xs) else f"{len(xs)} resolutions in one meeting", "sub": f"{len(xs)} resolutions: " + ", ".join(x["title"] for x in xs[:3]) + " and others", "to": f"/roc/resolutions/meeting/{mid}", "count": len(xs), "passed": all(x["passed"] for x in xs), "draft": any(x["draft"] for x in xs), "open": any(x["open"] for x in xs), "locked": all(x["locked"] for x in xs), "file": any(x["file"] for x in xs), "delete": None})
    out.sort(key=lambda x: (not x["open"], x["by"] or date.max, -(x["on"] or date.min).toordinal()))
    return {"resolutions": out, "who": sd.WHO, "tiles": {"pass": sum(x["count"] for x in out if x["draft"]), "file": sum(bool(x.get("file")) for x in out), "sign": sign, "year": sum(x["count"] for x in out if x["passed"] and x["on"] and du.fy_of(x["on"]) == this)}, "companies": _companies(ctx, rows)}


def _companies(ctx: Ctx, rows: list[dict]) -> list[dict]:
    """With the day of incorporation, for the first Board meeting, and the classes of shares."""
    from app.models import RocCompany

    inc = {r.client_id: r.data.get("incorporated") for r in ctx.db.scalars(select(RocCompany).where(RocCompany.client_id.in_([r["id"] for r in rows] or [0])))}
    return [{"id": r["id"], "name": r["name"], "incorporated": inc.get(r["id"]), "can": any(has_permission(ctx, r["id"], m, "prepare") for m in FILE_MODULES)} for r in sorted(rows, key=lambda r: r["name"])]


@router.get("/standard")
def standards(ctx: Ctx = Depends(current_ctx)):
    """The book of standard resolutions, in the words of the firm."""
    mine = _firm_words(ctx, ctx.firm_id)
    rows = [sd.of(k, s.who, mine) for k, s in sd.ALL.items()]
    say = lambda s: {"key": s.key, "group": s.group, "who": s.who, "title": s.title, "about": s.about, "how": s.how, "kind": s.kind if s.who == "members" else None, "need": pz.NEED.get(s.need), "text": s.text, "note": s.note, "minutes": s.minutes, "changed": s.key in mine, "names": {**{n: v for n, v in sd.AUTO.items() if n in sd.known(s)}, **{a.key: a.label for a in s.asks}}, "used": sorted(sd.names_in(s.text + s.note + s.minutes))}  # noqa: E731
    return {"rows": [say(s) for s in rows if s.key != "bank_first"], "groups": sd.GROUPS, "who": sd.WHO, "first": len(sd.FIRST), "links": [{"title": t, "about": a, "to": to, "who": who} for t, a, to, who in sd.LINKS], "can_change": ctx.is_firm_admin}


class WordsIn(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    text: str = Field(min_length=20, max_length=6000)
    note: str = Field("", max_length=2000)
    minutes: str = Field("", max_length=4000)


@router.put("/standard/{key}")
def put_words(key: str, body: WordsIn, ctx: Ctx = Depends(require_firm_admin)):
    s = sd.ALL.get(key)
    if s is None or key == "bank_first" or ctx.firm_id is None:
        raise HTTPException(404, "Not found")
    if odd := (sd.names_in(body.text + body.note + body.minutes) - sd.known(s)):
        raise HTTPException(400, f"The app does not know {yr.joined(sorted('{' + x + '}' for x in odd))}. Use only the names in the list.")
    if "RESOLVED THAT" not in body.text.upper():
        raise HTTPException(400, "A resolution has the words RESOLVED THAT")
    mine = dict(_firm_words(ctx, ctx.firm_id))
    mine[key] = {"title": body.title.strip(), "text": body.text.strip(), "note": body.note.strip(), "minutes": body.minutes.strip()}
    if key == "bank_open":
        mine["bank_first"] = {k: v for k, v in mine[key].items() if k != "title"}
    base._rule(ctx, "words", mine)
    return {"ok": True}


@router.delete("/standard/{key}")
def drop_words(key: str, ctx: Ctx = Depends(require_firm_admin)):
    """Back to the words of the app."""
    mine = {k: v for k, v in _firm_words(ctx, ctx.firm_id).items() if k != key and not (key == "bank_open" and k == "bank_first")}
    if mine:
        base._rule(ctx, "words", mine)
    elif ctx.firm_id:
        ctx.db.execute(delete(RocRule).where(RocRule.firm_id == ctx.firm_id, RocRule.key == "words"))
        base.audit(ctx.db, ctx.user, "roc.rule", "roc_rule", "words", before={"key": key}, after=None)
    return {"ok": True}


# ---- making them -----------------------------------------------------------------------------------------------------------------------------------
class NewIn(BaseModel):
    who: Literal["board", "members", "preference", "creditors", "debenture"]
    key: str = Field("own", max_length=30)


def _make_one(ctx: Ctx, c: Client, f: yr.File, who: str, key: str) -> RocWork:
    s = sd.of(key, who, {})
    if s is None:
        raise HTTPException(404, "This standard resolution is not there")
    board = [d["who"] for d in f.board(f.today)]
    if not board:
        raise HTTPException(409, "There are no Directors in the company record yet. Record them first.")
    now = f.at(f.today)
    vals: dict = {a.key: [board[0]] if a.key == "who" else board[:2] for a in s.asks if a.kind == "signers"}
    if key in ("bank_open", "bank_first"):
        vals["who"] = board[:2]
    if s.effect == "auditor" and now.auditors:
        vals |= {"firm": now.auditors[-1]["name"], "frn": now.auditors[-1]["frn"]}
    if s.effect == "capital" and now.classes:
        vals["cls"] = next(iter(now.classes))
    cls = next((x for x in now.classes if "pref" in x.lower()), next(iter(now.classes), "") if len(now.classes) == 1 else "") if who == "preference" else ""
    x = pz.Res(who=who, key=key, how=s.how[0], values=vals, by=board[0], cls=cls)
    data: dict = {"res": x.model_dump(mode="json")}
    if cls:
        data["own"] = pz.Own(holders=_members_of(f, cls, f.today)).model_dump(mode="json")
    w = RocWork(firm_id=c.firm_id, client_id=c.id, kind="pass", data=data, created_by=ctx.user.id)
    ctx.db.add(w)
    ctx.db.flush()
    return w


def _members_of(f: yr.File, cls: str, on: date) -> list[dict]:
    got = {i: n for (i, k), n in f.at(min(on, f.today)).holders().items() if k == cls and n}
    return [{"name": f.who(i), "folio": f.people[i]["folio"] or "", "value": n} for i, n in sorted(got.items(), key=lambda y: -y[1])]


@router.post("/clients/{cid}/resolutions")
def add(cid: int, body: NewIn, ctx: Ctx = Depends(current_ctx)):
    c, f, _ = ap._open(ctx, cid, "prepare", lock=True)
    w = _make_one(ctx, c, f, body.who, body.key)
    base._log(ctx, "pass_add", c, "roc_work", w.id, standard=body.key, who=body.who)
    return {"id": w.id}


class FirstIn(BaseModel):
    on: date
    keys: list[str] = Field(default=list(sd.FIRST), min_length=1, max_length=20)


@router.post("/clients/{cid}/resolutions/first")
def first_meeting(cid: int, body: FirstIn, ctx: Ctx = Depends(current_ctx)):
    """The first Board meeting after incorporation, with its resolutions on one agenda."""
    c, f, _ = ap._open(ctx, cid, "prepare", lock=True)
    if not set(body.keys) <= set(sd.FIRST):
        raise HTTPException(400, "Choose from the list")
    was = {w.data.get("res", {}).get("key") for w in ctx.db.scalars(select(RocWork).where(RocWork.client_id == c.id, RocWork.kind == "pass"))}
    if {"certificate", "first_directors"} & was & set(body.keys):
        raise HTTPException(409, "The resolutions of the first Board meeting are already here. Open them in the list.")
    mid = ry.add_meeting(c.id, ry._fy_for(ctx, c.id, body.on), ry.NewMeetingIn(type="Board", on=body.on), ctx)["id"]
    ids = [_make_one(ctx, c, f, "board", k).id for k in sd.FIRST if k in body.keys]
    m = ctx.db.get(RocMeeting, mid)
    m.data = {**m.data, "items": [yr.Item(key="pass", work=i).model_dump(mode="json") for i in ids]}
    base._log(ctx, "pass_first", c, "roc_meeting", mid, on=body.on, works=ids)
    return {"meeting": mid}


class TogetherIn(BaseModel):
    on: date
    keys: list[str] = Field(min_length=1, max_length=20)
    board: int | None = None  # the Board meeting that calls it


@router.post("/clients/{cid}/resolutions/together")
def together(cid: int, body: TogetherIn, ctx: Ctx = Depends(current_ctx)):
    """One meeting of the members with more than one resolution, such as the first one after incorporation."""
    c, f, _ = ap._open(ctx, cid, "prepare", lock=True)
    if any((s := sd.ALL.get(k)) is None or s.who != "members" for k in body.keys):
        raise HTTPException(400, "Choose from the list")
    b = next((m for m in f.meetings if m["id"] == body.board and m["type"] == "Board" and not m["held"]), None) if body.board else None
    if b and b["on"] > body.on:
        raise HTTPException(400, f"The Board meeting is on {rc.dmy(b['on'])}. The members' meeting comes after it.")
    mid, made = None, []
    for key in dict.fromkeys(body.keys):
        w = _make_one(ctx, c, f, "members", key)
        mid = ap.on_agenda(ctx, *_one(ctx, w.id, "prepare"), "general", ap.MeetingIn(meeting=mid) if mid else ap.MeetingIn(on=body.on))["meeting"]
        made.append(w.id)
    if b:
        ap.on_agenda(ctx, *_one(ctx, made[0], "prepare"), "board", ap.MeetingIn(meeting=b["id"]))
    base._log(ctx, "pass_together", c, "roc_meeting", mid, on=body.on, works=made)
    return {"meeting": mid}


# ---- one of them ------------------------------------------------------------------------------------------------------------------------------------
def _meet(ctx: Ctx, f: yr.File, k: pz.Case, m: dict | None, kept: dict) -> dict | None:
    out = ap._meet(ctx, f, k, m, kept)
    if out and m:
        out["extra"] = [yr.told(f, m, y)["title"] for y in m["items"] if y.get("work") != k.id and y["key"] in ("pass", "pass_call")] if k.main != "general" or m["type"] != "Board" else []
    return out


@router.get("/resolutions/{wid}")
def resolution(wid: int, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid)
    files, kept, x, s = _kept(ctx, c.id, w.id), ry._kept(ctx, c.id), k.x, k.s
    gone = [e.cancel_reason for v in (w.data.get("marks") or {}).values() if v["event"] and (e := ctx.db.get(RocEvent, v["event"])) and e.cancelled_at] + list((w.data.get("undone") or {}).values())
    m = k.general if k.main == "general" else k.board if k.main == "board" else None
    can_meet = lambda board: [{"id": y["id"], "on": y["on"], "no": y["no"] or y["type"], "held": y["held"]} for y in reversed(f.meetings) if (y["type"] == "Board") == board and y["id"] and not ry._signed_id(ctx, c.id, y["id"]) and (not y["held"] or board and ctx.is_firm_admin)]  # noqa: E731
    board = f.board(min(k.circ.sent_on or f.today, f.today))
    return {
        "delete": ry.stand(ctx, c.id, ry.over(k, files), ry.recorded(k, files)), "edited": w.data.get("edited"), "id": w.id, "client": c.id, "name": c.name, "res": x.model_dump(mode="json"), "title": k.title, "who": sd.WHO[x.who], "unit": k.unit, "main": k.main, "asks": k.asks, "begins": k.begins, "own_words": s.key == "own", "ways": s.how, "need": pz.NEED.get(s.need),
        "can": {a: any(has_permission(ctx, c.id, y, a) for y in FILE_MODULES) for a in ("prepare", "approve")}, "marks": {p: v["result"] for p, v in k.marks.items()}, "locked": bool(k.marks or m and m["held"]), "cancelled": gone[-1] if gone and not k.marks else None,
        "asked": [{"key": a.key, "label": a.label, "kind": a.kind, "options": a.options, "need": a.need, "hint": a.hint, "default": a.default} for a in s.asks], "text": k.text, "drift": k.fixed("text") is not None and (k.fixed("text"), k.fixed("title")) != _now(k), "standard": k.words(s.text), "mine": x.text is not None, "state": pz.state(k, files), "steps": pz.steps(k, files), "checks": pz.checks(k),
        "papers": [{"key": p.key, "name": p.name, "group": p.group, "later": p.later, "left": [] if p.later else pp.blanks(p.make())} for p in pz.papers(k)], "board": _meet(ctx, f, k, k.board, kept), "general": _meet(ctx, f, k, k.general, kept), "meetings": {"board": can_meet(True), "general": can_meet(False)},
        "words": {"board": pz.words(k, k.board or {"type": "Board", "on": f.today}, {"board": "pass", "general": "pass_call", "own": "pass_note"}[k.main]), "general": pz.words(k, k.general or {"type": "EGM", "on": f.today}, "pass") if k.main == "general" else None},
        "circ": k.circ.model_dump(mode="json"), "own": k.own.model_dump(mode="json"), "tally": pz.tally(k) if k.main == "own" else None, "voters": [{"id": d["who"], "name": f.who(d["who"]), "interested": d["who"] in x.interested} for d in board], "classes": [{"cls": y, "issued": f.at(f.today).issued(y), "shares": v["shares"], "face": v["face"]} for y, v in f.at(f.today).classes.items()],
        "forms": [{"title": d["form"], "what": d["what"], "rows": pz.form(k) if d["form"] == "MGT-14" else [], "ready": True, "key": d["key"], "by": d["by"], "done": d["done"]} for d in k.filed.values()], "mgt14": pz.mgt14(k), "todo": pz.todo(k), "effect": s.effect, "effect_on": pz._from(k) if s.effect else None, "entered": k.entered,
        "people": list(f.people.values()), "directors": [d["who"] for d in f.board(f.today)], "kept": [{"key": y, "name": n, "files": files[y]} for y, n in pz.KEPT.items() if k.main == "own" or y not in ("minutes", "consents")],
    }


def _now(k: pz.Case) -> tuple[str, str]:
    """Its words as they would be made now. The minutes may have others, changed on the page of the meeting."""
    k.loose = True
    out = (k.text, k.title)
    k.loose = False
    return out


def _typed_in(f: yr.File, k: pz.Case, body: dict) -> pz.Res:
    try:
        d = pz.Res.model_validate({**body, "who": k.x.who, "key": k.x.key})
    except ValidationError as e:
        raise HTTPException(400, base._words(e)) from e
    if d.how not in k.s.how:
        raise HTTPException(400, "This can't be passed in this way")
    people = {i for v in d.values.values() if isinstance(v, list) for i in v} | set(d.interested) | ({d.by} if d.by else set())
    if not people <= set(f.people):
        raise HTTPException(400, "Choose a person from the list")
    known = {a.key for a in k.s.asks} | {f"{a.key}_other" for a in k.s.asks if a.kind == "signers"}
    d.values = {n: v for n, v in d.values.items() if n in known and v not in (None, "", [])}
    for a in k.s.asks:
        _right(a, d.values.get(a.key))
    if d.text is not None and not d.text.strip():
        d.text = None
    return d


@router.post("/resolutions/{wid}/preview")
def preview(wid: int, body: dict, ctx: Ctx = Depends(current_ctx)):
    """The words as they become with what is typed, before it is saved."""
    _, _, f, k = _one(ctx, wid)
    k.x, k.loose = _typed_in(f, k, body), True
    return {"text": k.text, "title": k.title, "standard": k.words(k.s.text), "left": pz.lacks(k)}


@router.put("/resolutions/{wid}")
def change(wid: int, body: dict, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    why = body.pop("edit_reason", None)

    def apply() -> None:
        _change(ctx, w, c, f, k, body)

    if ed.locked(k):
        return ed.rework(ctx, w, why, apply)
    if k.circular and k.circ.sent_on:
        raise HTTPException(409, "It is sent to the Directors, so its words stay. Take away the day it was sent to change it.")
    apply()
    return {"ok": True}


def _change(ctx: Ctx, w: RocWork, c: Client, f: yr.File, k: pz.Case, body: dict) -> None:
    d = _typed_in(f, k, body)
    was, cls = k.main, k.x.cls
    w.data = {**w.data, "res": d.model_dump(mode="json")}
    if d.how != k.x.how and k.board:
        if k.board["held"]:
            raise HTTPException(409, "The meeting is recorded as held, so this can't be changed like this")
        ap._take_off(ctx, k, "board")
    elif was == "board" and k.board:
        k.x = d
        m, want = ctx.db.get(RocMeeting, k.board["id"]), pz.interested(k)
        m.data = {**m.data, "items": [{**y, "interested": want} if y.get("work") == w.id else y for y in m.data["items"]]}
    elif was == "general" and k.general and k.s.key == "own":
        m = ctx.db.get(RocMeeting, k.general["id"])
        m.data = {**m.data, "items": [{**y, "kind": d.kind} if y.get("work") == w.id else y for y in m.data["items"]]}
    if d.who == "preference" and d.cls != cls:
        w.data = {**w.data, "own": {**k.own.model_dump(mode="json"), "holders": pz.Own(holders=_members_of(f, d.cls, f.today)).model_dump(mode="json")["holders"]}}
    base._log(ctx, "pass", c, "roc_work", w.id)


def _right(a: sd.Ask, v) -> None:
    """A date, an amount or a number that can't be read is told at once."""
    if v is None or a.kind in ("text", "long", "signers", "pick", "cls"):
        return
    try:
        if a.kind == "date":
            date.fromisoformat(str(v))
        elif a.kind in ("money", "rate"):
            if not 0 <= rc.D(str(v)) < 10**13:
                raise ValueError
        elif a.kind == "number" and not 0 < int(str(v)) < 10**12:
            raise ValueError
    except (ValueError, ArithmeticError) as e:
        raise HTTPException(400, f"{a.label.replace(' ₹', '')}: type {'a date' if a.kind == 'date' else 'a number'}") from e


def _open_still(k: pz.Case) -> None:
    if k.marks:
        raise HTTPException(409, "The decision is recorded, so this can't be changed. Undo it first.")


@router.delete("/resolutions/{wid}")
def drop(wid: int, background: BackgroundTasks, body: ry.DropIn | None = None, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    _hand_over(ctx, k)
    return ry.drop_work(ctx, w, c, f, k, _kept(ctx, c.id, w.id), body, background)


def _mine(k: pz.Case, m: dict) -> bool:
    return any(y.get("work") == k.id for y in m["items"])


def _hand_over(ctx: Ctx, k: pz.Case) -> None:
    """The Board's call of a members' meeting goes over to another resolution of that meeting, when this one goes."""
    if k.main != "general" or not k.general or not k.board or k.board["held"]:
        return
    other = next((y["work"] for y in k.general["items"] if y["key"] == "pass" and y.get("work") not in (None, k.id)), None)
    if other:
        m = ctx.db.get(RocMeeting, k.board["id"])
        m.data = {**m.data, "items": [{**y, "work": other} if y["key"] == "pass_call" and y.get("work") == k.id else y for y in m.data["items"]]}


@router.post("/resolutions/{wid}/files/{key}")
def keep(wid: int, key: str, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    w, c, _, _ = _one(ctx, wid, "prepare")
    if key not in pz.KEPT:
        raise HTTPException(404, "Not found")
    return base._keep(ctx, c, file, register=f"w{w.id}:{key}")


class TickIn(BaseModel):
    done: bool


@router.put("/resolutions/{wid}/ticks/{key}")
def tick(wid: int, key: str, body: TickIn, ctx: Ctx = Depends(current_ctx)):
    """The work after it, which has no form here."""
    w, c, _, k = _one(ctx, wid, "prepare")
    if key not in {d["key"] for d in pz.todo(k)}:
        raise HTTPException(404, "Not found")
    if k.done(k.main) != "passed":
        raise HTTPException(409, "Record the decision first")
    if not body.done and ry.over(k, _kept(ctx, c.id, w.id)):
        base._super(ctx)
    w.data = {**w.data, "ticks": sorted({*k.ticks, key} if body.done else set(k.ticks) - {key})}
    base._log(ctx, "pass_tick", c, "roc_work", w.id, work=k.s.after[int(key)][0], done=body.done)
    return {"ok": True}


# ---- a circulation, and the meeting or the consents of a class or of the creditors ------------------------------------------------------------------
@router.put("/resolutions/{wid}/circulation")
def put_circulation(wid: int, body: dict, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    if not k.circular:
        raise HTTPException(409, "This resolution does not go by circulation")
    why = body.pop("edit_reason", None)

    def apply() -> None:
        _circulation(ctx, w, c, f, k, body)

    if k.marks:
        return ed.rework(ctx, w, why, apply, force=True)
    apply()
    return {"ok": True}


def _circulation(ctx: Ctx, w: RocWork, c: Client, f: yr.File, k: pz.Case, body: dict) -> None:
    try:
        d = pz.Circ.model_validate(body)
    except ValidationError as e:
        raise HTTPException(400, base._words(e)) from e
    if d.sent_on and not f.inc <= d.sent_on <= f.today:
        raise HTTPException(400, "Type the day it was sent, after it is sent")
    if d.replies and not d.sent_on:
        raise HTTPException(400, "Type the day it was sent first")
    if len({r.who for r in d.replies}) != len(d.replies) or not {r.who for r in d.replies} <= {x["who"] for x in f.board(min(d.sent_on or f.today, f.today))}:
        raise HTTPException(400, "Each Director replies once")
    if any(r.on > f.today or r.on < d.sent_on for r in d.replies):
        raise HTTPException(400, "A reply comes after the day it was sent, and not in the future")
    if d.reply_by and d.sent_on and d.reply_by < d.sent_on:
        raise HTTPException(400, "The last day to reply is before the day it was sent")
    if d.sent_on and pz.lacks(k):
        raise HTTPException(400, f"Still to type: {yr.joined(pz.lacks(k))}")
    if not d.no and d.sent_on:
        year = du.fy_of(d.sent_on)
        n = sum(1 for o in ctx.db.scalars(select(RocWork).where(RocWork.client_id == c.id, RocWork.kind == "pass", RocWork.id != w.id)) if (x := (o.data.get("circ") or {}).get("sent_on")) and du.fy_of(date.fromisoformat(x)) == year and date.fromisoformat(x) <= d.sent_on)
        d.no = f"{n + 1:02d}/{du.fy(year)}"
    if d.sent_on and not d.reply_by:
        d.reply_by = d.sent_on + timedelta(days=7)
    w.data = {**w.data, "circ": d.model_dump(mode="json")}
    base._log(ctx, "pass_circulation", c, "roc_work", w.id, sent=d.sent_on)


@router.put("/resolutions/{wid}/own")
def put_own(wid: int, body: dict, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    if k.main != "own" or k.circular:
        raise HTTPException(409, "This resolution goes to a meeting of the company")
    why = body.pop("edit_reason", None)

    def apply() -> None:
        _theirs(ctx, w, c, f, body)

    if k.marks:
        return ed.rework(ctx, w, why, apply, force=True)
    apply()
    return {"ok": True}


def _theirs(ctx: Ctx, w: RocWork, c: Client, f: yr.File, body: dict) -> None:
    try:
        d = pz.Own.model_validate(body)
    except ValidationError as e:
        raise HTTPException(400, base._words(e)) from e
    if d.on and not f.inc <= d.on <= f.today + timedelta(days=400):
        raise HTTPException(400, "The date of the meeting is not right")
    if d.notice_on and d.on and d.notice_on > d.on:
        raise HTTPException(400, "The notice is dated after the meeting")
    if d.start and d.end and d.end < d.start:
        raise HTTPException(400, "The meeting ends before it starts")
    if any(y.on and y.on > f.today for y in d.holders):
        raise HTTPException(400, "A consent can't come in the future")
    w.data = {**w.data, "own": d.model_dump(mode="json")}
    base._log(ctx, "pass_own", c, "roc_work", w.id, on=d.on, holders=len(d.holders))


@router.post("/resolutions/{wid}/holders")
async def read_holders(wid: int, file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    """Reads the names and amounts of an Excel sheet. They are shown, and count once they are saved."""
    _one(ctx, wid, "prepare")
    try:
        sheet_ = load_workbook(io.BytesIO(store.read_now(file)[1]), data_only=True, read_only=True).worksheets[0]
        rows = [list(r) for r in sheet_.iter_rows(values_only=True, max_row=1100, max_col=20)]
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001  (openpyxl raises many kinds for a file that is not a workbook)
        raise HTTPException(400, "The file could not be read. Use an Excel sheet (.xlsx).") from e
    heads = [re.sub(r"[^a-z]", "", str(x or "").lower()) for x in (rows[0] if rows else [])]
    n_at, v_at = (next((i for i, x in enumerate(heads) if x.startswith(w)), None) for w in ("name", "amount"))
    if n_at is None or v_at is None:
        raise HTTPException(400, "The first row needs the headings Name and Amount")
    out, bad = [], []
    for n, r in enumerate(rows[1:], 2):
        name = _text(r[n_at])
        if not name or name.lower() in ("total", "grand total"):
            continue
        try:
            v = _money(r[v_at])
            if v is None or v <= 0:
                raise ValueError
            out.append({"name": name[:200], "folio": "", "value": str(v), "came": "", "by": "", "vote": "", "on": None})
        except (ValueError, ArithmeticError):
            bad.append(f"Row {n}: the amount is not right")
    if bad or not out:
        raise HTTPException(400, "; ".join(bad[:5]) or "There are no names in the sheet")
    return {"holders": out}


@router.get("/resolutions/{wid}/holders.xlsx")
def holders_sheet(wid: int, ctx: Ctx = Depends(current_ctx)):
    _, c, _, k = _one(ctx, wid)
    return _file(plain_sheet("List", ["Name", "Amount"], [[y.name, y.value] for y in k.own.holders]), f"List {c.name}.xlsx")


# ---- its meeting, and what was decided ----------------------------------------------------------------------------------------------------------------
@router.post("/resolutions/{wid}/{part}/meeting")
def put_on_agenda(wid: int, part: ap.Part, body: ap.MeetingIn, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    if part == "board" and k.circular and not k.done("own"):
        raise HTTPException(409, "Record the result of the circulation first. Then it is noted at the next Board meeting.")
    if part == "board" and k.main == "own" and not k.circular:
        raise HTTPException(400, "This goes to its own meeting")
    if k.main == "general" and part == "board" and k.board and not _mine(k, k.board):
        raise HTTPException(409, f"The Board meeting of {rc.dmy(k.board['on'])} calls this members' meeting already, together with its other resolutions")
    if part == "general" and k.general:
        _hand_over(ctx, k)
        ctx.db.flush()
        w, c, f, k = _one(ctx, wid, "prepare")
    return ap.on_agenda(ctx, w, c, f, k, part, body)


@router.delete("/resolutions/{wid}/{part}/meeting")
def take_off_agenda(wid: int, part: ap.Part, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "prepare")
    if k.main == "general" and part == "board" and k.board and not _mine(k, k.board):
        raise HTTPException(409, "It is called together with another resolution of that meeting. Take it off on the page of the Board meeting.")
    if part == "general":
        _hand_over(ctx, k)
        ctx.db.flush()
        w, c, f, k = _one(ctx, wid, "prepare")
        if k.board and not k.board["held"] and _mine(k, k.board):
            ap._take_off(ctx, k, "board")
    return ap.off_agenda(ctx, w, c, f, k, part)


def _record(ctx: Ctx, w: RocWork, c: Client, f: yr.File, k: pz.Case, part: str, passed: bool, on: date) -> None:
    """The result, what it asks the Registrar for, and the change in the company record where its day has come."""
    made = None
    if passed and pz.mgt14(k):
        made = ap._enter(ctx, c, "resolution", on, {"title": k.title[:300], "by": sd.WHO[k.x.who], "section": (k.s.section if k.s.key != "own" else k.x.section)[:200]})
    w.data = {**w.data, "marks": {**{p: v for p, v in (w.data.get("marks") or {}).items() if p in k.marks}, part: {"result": "passed" if passed else "lost", "event": made, "more": [], "on": on.isoformat(), **({"title": k.title, "text": k.text} if part == "own" else {}), "by": ctx.user.name, "at": datetime.now(timezone.utc).isoformat()}}, "undone": {}}
    ctx.db.flush()
    if passed and (e := pz.entry_of(k)) and e[1] <= f.today:
        _effect(ctx, w, c, k, e)
    base._log(ctx, "pass_decided", c, "roc_work", w.id, part=part, passed=passed, on=on)


def _effect(ctx: Ctx, w: RocWork, c: Client, k: pz.Case, e: tuple[str, date, dict]) -> None:
    kind, on, data = e
    i = ap._enter(ctx, c, kind, max(on, k.f.inc), data)
    w.data = {**w.data, "marks": {**w.data["marks"], "entry": {"result": "passed", "event": i, "more": [], "by": ctx.user.name, "at": datetime.now(timezone.utc).isoformat()}}}
    ctx.db.flush()


@router.post("/resolutions/{wid}/{part}/decide")
def decide(wid: int, part: Literal["board", "general", "own"], body: ap.DecideIn, ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid, "approve")
    if part != k.main:
        raise HTTPException(400, "This resolution is not decided there")
    if part != "own":
        ap.settle_meeting(ctx, w, c, f, k, part, body)
        w, c, f, k = _one(ctx, wid, "approve")
        _record(ctx, w, c, f, k, part, body.passed, getattr(k, part)["on"])
        return {"ok": True}
    _open_still(k)
    if not body.really:
        raise HTTPException(400, "Confirm that this was really decided")
    if miss := pz.lacks(k):
        raise HTTPException(400, f"Still to type: {yr.joined(miss)}")
    r = pz.tally(k)
    if body.passed and not r["ok"]:
        raise HTTPException(400, f"By what is typed it is not passed. {r['text']}.")
    if k.circular:
        if not k.circ.sent_on:
            raise HTTPException(400, "Type the day it was sent first")
        on = r["on"] if body.passed else max([x.on for x in k.circ.replies] + [k.circ.sent_on])
    elif k.x.how == "meeting":
        if not k.own.on:
            raise HTTPException(400, "Type the day of the meeting first")
        if k.own.on > f.today:
            raise HTTPException(400, "The day of the meeting is still to come")
        if not (k.own.start and k.own.end and k.own.chair):
            raise HTTPException(400, "Fill in who took the chair, and when the meeting started and ended")
        on = k.own.on
    else:
        if body.passed and any(y.vote == "yes" and not y.on for y in k.own.holders):
            raise HTTPException(400, "Type the day each consent was received")
        on = r["on"] if body.passed else f.today
    _record(ctx, w, c, f, k, "own", body.passed, on)
    return {"ok": True}


@router.post("/resolutions/{wid}/enter")
def enter(wid: int, ctx: Ctx = Depends(current_ctx)):
    """The change for the company record, when its day came later than the decision."""
    w, c, f, k = _one(ctx, wid, "approve")
    if k.done(k.main) != "passed" or k.entered or not (e := pz.entry_of(k)):
        raise HTTPException(409, "There is nothing to enter")
    if e[1] > f.today:
        raise HTTPException(400, f"It counts from {rc.dmy(e[1])}. Enter it on that day or later.")
    _effect(ctx, w, c, k, e)
    return {"ok": True}


def _again(ctx: Ctx, w: RocWork, was: dict) -> None:
    w, c, f, k = _one(ctx, w.id, "approve")
    passed = was["marks"][k.main]["result"] == "passed"
    if k.main == "own":
        decide(w.id, "own", ap.DecideIn(really=True, passed=passed), ctx)
    else:
        _record(ctx, w, c, f, k, k.main, passed, getattr(k, k.main)["on"])


ed.AGAIN["pass"] = _again


@router.post("/resolutions/{wid}/undo")
def undo(wid: int, body: base.ReasonIn, ctx: Ctx = Depends(current_ctx)):
    """Recorded by mistake. The entries are cancelled and stay to be seen, with the reason. A meeting stays as held."""
    w, c, _, k = _one(ctx, wid, "approve")
    ed.boss(ctx)
    if not k.marks:
        raise HTTPException(409, "No decision is recorded")
    if k.circular and k.board and k.board["held"]:
        raise HTTPException(409, "The Board noted it at a meeting that is held. Undo that on the page of the meeting first.")
    if d := next((d for d in k.filed.values() if d["done"]), None):
        raise HTTPException(409, f"{d['form']} is marked as filed. Take that mark away first.")
    for part in ("entry", k.main):
        if (v := k.marks.get(part)) and v["event"] and (e := ctx.db.get(RocEvent, v["event"])) and e.cancelled_at is None:
            base.cancel(v["event"], body, ctx)
    w.data = {**w.data, "marks": {}, "ticks": [], "undone": {k.main: " ".join(body.reason.split())}}
    base._log(ctx, "pass_undo", c, "roc_work", w.id, reason=body.reason)
    return {"ok": True}


# ---- a meeting with many of them, such as the first Board meeting ---------------------------------------------------------------------------------------
@router.get("/resolution-meetings/{mid}")
def meeting_of(mid: int, ctx: Ctx = Depends(current_ctx)):
    m, c, f, x = ry._one(ctx, mid)
    events, kept = base._events(ctx, c.id), ry._kept(ctx, c.id)
    rows, seen = [], set()
    for y in x["items"]:
        w = ctx.db.get(RocWork, y["work"]) if y.get("work") else None
        t = yr.told(f, x, y)
        if w and w.kind == "pass" and y["key"] == "pass":
            k = ry._seat(ctx, c, f, events, w)
            seen.add(k.s.key)
            files = {n: kept.get(f"w{w.id}:{n}", []) for n in pz.KEPT}
            rows.append({"id": w.id, "title": k.title, "about": k.s.about, "left": pz.lacks(k), "mark": k.done(k.main), "last": f.inc + timedelta(days=k.s.last) if k.s.last else None, "text": t["resolution"], "after": [{**d, "form": None} for d in pz.todo(k)] + [{"key": d["key"], "text": f"File {d['form']}", "by": d["by"], "done": bool(d["done"]), "form": d["form"]} for d in k.filed.values()], "delete": ry.stand(ctx, c.id, ry.over(k, files), ry.recorded(k, files))})
        else:
            rows.append({"id": None, "title": t["title"], "about": "On the agenda of the meeting", "left": [], "mark": None, "last": None, "text": t["resolution"], "after": [], "delete": None})
    dues = [{"text": a, "by": f.inc + timedelta(days=n)} for a, n in (("First Board meeting", 30), ("First Auditors, by the Board", 30), ("Share certificates to the subscribers", 60), ("Form INC-20A", 180))] if seen & {"certificate", "first_directors"} else []
    return {"id": m.id, "client": c.id, "name": c.name, "first": bool(dues), "incorporated": f.inc, "type": m.type, "signed": ry._signed(ctx, m), "can": {a: any(has_permission(ctx, c.id, y, a) for y in FILE_MODULES) for a in ("prepare", "approve")}, "meeting": {**ry._meeting_out(f, x, kept), "ready": bool(x["start"] and x["end"] and x["chair"]), "notice_on": x["notice_on"], "papers": [{"key": p.key, "name": p.name, "later": p.later, "left": pp.blanks(p.make())} for p in yr.papers_of(f, x)]},
            "checks": yr.checks(f, x), "rows": rows, "dates": dues, "more": [{"key": n, "title": sd.ALL[n].title} for n in sd.FIRST if n not in seen] if dues else []}


class SetIn(BaseModel):
    really: bool


@router.post("/resolution-meetings/{mid}/decide")
def decide_all(mid: int, body: SetIn, ctx: Ctx = Depends(current_ctx)):
    """All of them were passed. One that was not passed is recorded on its own page first."""
    m, c, f, x = ry._one(ctx, mid, "approve")
    part = "board" if m.type == "Board" else "general"
    ids = [y["work"] for y in x["items"] if y["key"] == "pass" and y.get("work")]
    left = [i for i in ids if not (ctx.db.get(RocWork, i).data.get("marks") or {}).get(part)]
    if not left:
        raise HTTPException(409, "They are all recorded")
    for i in left:
        decide(i, part, ap.DecideIn(really=body.really, passed=True), ctx)
        ctx.db.flush()
    return {"done": len(left)}


@router.post("/resolution-meetings/{mid}/add")
def add_to(mid: int, body: NewIn, ctx: Ctx = Depends(current_ctx)):
    """One more on the same agenda."""
    m, c, f, x = ry._one(ctx, mid, "prepare")
    if x["held"]:
        raise HTTPException(409, "The meeting is recorded as held")
    if body.who != ("board" if m.type == "Board" else "members"):
        raise HTTPException(400, "This is for another meeting")
    w = _make_one(ctx, c, f, body.who, body.key)
    _, _, _, k = _one(ctx, w.id, "prepare")
    m.data = {**m.data, "items": [*m.data["items"], *(y.model_dump(mode="json") for y in pz.agenda(k, "board" if m.type == "Board" else "general"))]}
    base._log(ctx, "pass_add", c, "roc_work", w.id, standard=body.key, meeting=mid)
    return {"id": w.id}


# ---- papers ----------------------------------------------------------------------------------------------------------------------------------------
@router.get("/resolutions/{wid}/papers/{key}.{kind}")
def paper(wid: int, key: str, kind: Literal["pdf", "docx"], ctx: Ctx = Depends(current_ctx)):
    w, c, f, k = _one(ctx, wid)
    q = next((q for q in pz.papers(k) if q.key == key and not q.later), None)
    if q is None:
        raise HTTPException(404, "This paper is not in the list any more. Open the page again.")
    base._log(ctx, "paper_download", c, "roc_work", w.id, paper=key)
    return _file(ry._make(c, f, q.make(), q.name, kind, ry._own(ctx, c) if q.own else None, logo.of(c)), f"{q.name} {c.name}.{kind}", base.PDF if kind == "pdf" else ry.DOCX)


@router.get("/resolutions/{wid}/mgt14.xlsx")
def sheet(wid: int, ctx: Ctx = Depends(current_ctx)):
    _, c, _, k = _one(ctx, wid)
    return _file(plain_sheet("MGT-14", ["What the form asks", "Value"], pz.form(k)), f"MGT-14 {c.name}.xlsx")


@router.get("/resolutions/{wid}/papers.zip")
def all_papers(wid: int, ctx: Ctx = Depends(current_ctx)):
    """Every paper that can be made now, in Word and as a PDF, with those of its meetings."""
    w, c, f, k = _one(ctx, wid)
    own, mark, out = ry._own(ctx, c), logo.of(c), io.BytesIO()
    lot = [q for q in pz.papers(k) if not q.later] + [q for m in (k.board, k.general) if m for q in yr.papers_of(f, m) if not q.later]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for q in lot:
            es = q.make()
            for kind in ("docx", "pdf"):
                z.writestr(f"{q.group}/{q.name}.{kind}", ry._make(c, f, es, q.name, kind, own if q.own else None, mark))
        if pz.mgt14(k) and k.done(k.main) == "passed":
            z.writestr("After it is passed/MGT-14.xlsx", plain_sheet("MGT-14", ["What the form asks", "Value"], pz.form(k)))
    base._log(ctx, "paper_download", c, "roc_work", w.id, paper="all")
    return _file(out.getvalue(), f"Resolution {c.name}.zip", "application/zip")
