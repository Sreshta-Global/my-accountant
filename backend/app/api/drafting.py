"""Drafting: the notices of a client, and the reply to each: files for the AI, the clean copy, the answer, approval."""

import html
import re
import secrets
from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.core.audit import audit
from app.core.db import set_tenant
from app.core.deps import Ctx, current_ctx, has_permission, require_any
from app.core import logo
from app.core.storage import storage
from app.drafting import cite, doc, notices, pack
from app.drafting.mask import norm, restore
from app.jobs.runner import enqueue
from app.models import (Client, Draft, DraftFile, Firm, Job, PortalDoc, PortalRequest, RegItem, ReturnReco, TrackerKey, TrackerNotice, TrackerNoticeFile,
                        User, utcnow)
from app.portal import files, folders

router = APIRouter(prefix="/api/drafting", tags=["drafting"])
MAX_FILES = 30


# ---- the notices ----------------------------------------------------------------------------------------------------
@router.get("/notices")
def list_notices(client_id: int, ctx: Ctx = Depends(current_ctx)):
    require_any(ctx, client_id, "view")
    db = ctx.db
    c = db.get(Client, client_id)
    k = db.scalar(select(TrackerKey).where(TrackerKey.firm_id == c.firm_id, TrackerKey.revoked_at.is_(None)).order_by(TrackerKey.id.desc()))
    count = dict(db.execute(select(TrackerNoticeFile.notice_id, func.count()).where(TrackerNoticeFile.client_id == client_id).group_by(TrackerNoticeFile.notice_id)).all())
    drafts = {d.tracker_notice: d for d in db.scalars(select(Draft).where(Draft.client_id == client_id))}
    rows = db.scalars(select(TrackerNotice).where(TrackerNotice.client_id == client_id).order_by(TrackerNotice.due_on, TrackerNotice.id))
    return {"connected": k is not None, "updated_at": k.last_seen_at.isoformat() if k and k.last_seen_at else None,
            "notices": [{**_notice_out(n), "files": count.get(n.id, 0), "draft_id": d.id if (d := drafts.get(n.tracker_id)) else None,
                         "draft": d.status if d else None} for n in rows]}


def _notice_out(n: TrackerNotice) -> dict:
    return {"id": n.id, "area": n.area, "act": n.act, "name": n.name, "number": n.number, "dated": n.dated.isoformat(), "due_on": n.due_on.isoformat(), "period": n.period,
            "authority": n.authority, "amount": float(n.amount) if n.amount is not None else None, "status": n.status, "handler": n.handler}


@router.get("/find")
def find(notice: int, ctx: Ctx = Depends(current_ctx)):
    """For the button in the work tracker, which knows only its own number."""
    n = ctx.db.scalar(select(TrackerNotice).where(TrackerNotice.firm_id == ctx.firm_id, TrackerNotice.tracker_id == notice))
    if n is None:
        raise HTTPException(404, "This notice has not reached My Accountant yet. It comes within a minute of being saved in Work Tracker.")
    require_any(ctx, n.client_id, "view")
    d = notices.draft_of(ctx.db, n)
    return {"client_id": n.client_id, "notice_id": n.id, "draft_id": d.id if d else None}


@router.post("/notices/{notice_id}/start")
def start(notice_id: int, ctx: Ctx = Depends(current_ctx)):
    db = ctx.db
    n = db.scalar(select(TrackerNotice).where(TrackerNotice.id == notice_id).with_for_update())
    if n is None:
        raise HTTPException(404, "Notice not found")
    require_any(ctx, n.client_id, "prepare")
    d = notices.draft_of(db, n)
    if d:
        return {"id": d.id}
    old = db.scalar(select(Draft).where(Draft.firm_id == n.firm_id, Draft.tracker_notice == n.tracker_id))
    if old:  # the notice was moved to another client in the tracker; that client's draft stays with them
        old.tracker_notice = None
        db.flush()
    d = Draft(firm_id=n.firm_id, client_id=n.client_id, tracker_notice=n.tracker_id, title=f"{n.name}{f', {n.period}' if n.period else ''}"[:300], created_by=ctx.user.id)
    db.add(d)
    db.flush()
    audit(db, ctx.user, "draft.start", "draft", d.id, client_id=d.client_id, after={"notice": n.number})
    jobs = [_add(ctx, d, f"tracker:{f.tracker_id}", *_from_tracker(f)) for f in db.scalars(
        select(TrackerNoticeFile).where(TrackerNoticeFile.notice_id == n.id, TrackerNoticeFile.label.in_(("Notice", "Order"))).order_by(TrackerNoticeFile.id))]
    _run(ctx, jobs)
    return {"id": d.id}


# ---- one draft ------------------------------------------------------------------------------------------------------
def _draft(ctx: Ctx, did: int, action: str = "view", edit: bool = False, lock: bool = False) -> Draft:
    q = select(Draft).where(Draft.id == did)
    d = ctx.db.scalar(q.with_for_update() if lock or edit else q)
    if d is None:
        raise HTTPException(404, "Draft not found")
    require_any(ctx, d.client_id, action)
    if edit and d.status == "approved":
        raise HTTPException(409, "This draft is approved, so it can't be changed. The partner can open it again.")
    return d


def _approver(ctx: Ctx, d: Draft) -> bool:
    return ctx.is_firm_admin or ctx.db.get(Client, d.client_id).partner_id == ctx.user.id


def _registration(ctx: Ctx, d: Draft) -> int | None:
    return ctx.db.scalar(select(RegItem.registration_id).where(RegItem.draft_id == d.id).limit(1)) if d.kind in pack.PAPER else None


def _checks(ctx: Ctx, d: Draft) -> list[dict]:
    text = doc.text_of(doc.blocks(d.body))
    in_notice = {c["key"].rsplit(":", 1)[0] for f in ctx.db.scalars(select(DraftFile).where(DraftFile.draft_id == d.id, DraftFile.source.startswith("tracker:")))
                 for c in cite.find(f.text) if c["kind"] in ("section", "rule")}
    done = d.checks or {}
    who = dict(ctx.db.execute(select(User.id, User.name).where(User.id.in_([v["by"] for v in done.values()] or [0]))).all())
    return [{**c, "in_notice": c["key"].rsplit(":", 1)[0] in in_notice, "checked_by": who.get(done[c["key"]]["by"], "") if c["key"] in done else None}
            for c in cite.named(text, d.cited or [])]


def _gaps(body: str) -> list[str]:
    """What must not stand in a reply that goes out."""
    text = doc.text_of(doc.blocks(body))
    out = [m.group() for m in re.finditer(r"\[[A-Z]+(?:-[A-Z]+)*-\d+\]|\[CLIENT\]", text)]
    out += [m.group() for m in re.finditer(r"\bto be confirmed\b", text, re.I)]
    out += [m.group() for m in re.finditer(r"\[(?:insert|date|name|address|amount|place|signature|designation|enter|your|xx)[^\]\n]{0,60}\]", text, re.I)]
    return list(dict.fromkeys(out))


@router.get("/drafts/{did}")
def get_draft(did: int, ctx: Ctx = Depends(current_ctx)):
    return _out(ctx, _draft(ctx, did))


def _out(ctx: Ctx, d: Draft) -> dict:
    db = ctx.db
    n, firm, c = pack.notice_of(db, d), db.get(Firm, d.firm_id), db.get(Client, d.client_id)
    names = dict(db.execute(select(User.id, User.name).where(User.id.in_([x for x in (d.sent_by, d.approved_by, c.partner_id) if x] or [0]))).all())
    base = (firm.tracker_url or "").rstrip("/")
    return {"id": d.id, "kind": d.kind, "registration": _registration(ctx, d), "client_id": d.client_id, "title": d.title, "status": d.status, "note": d.note, "facts": d.facts, "body": d.body, "rev": d.rev,
            "points": d.points or [], "needed": d.needed or [], "warnings": d.warnings or [], "checks": _checks(ctx, d), "gaps": _gaps(d.body),
            "notice": {**_notice_out(n), "url": f"{base}/notices/{n.tracker_id}" if base else None} if n else None,
            "files": _files_out(ctx, d, n), "sent_by": names.get(d.sent_by), "approved_by": names.get(d.approved_by),
            "approved_at": d.approved_at.isoformat() if d.approved_at else None, "partner": names.get(c.partner_id), "can_approve": _approver(ctx, d),
            "can_edit": d.status != "approved" and any(has_permission(ctx, d.client_id, m, "prepare") for m in ("reco", "banking", "bills", "sales", "compliance"))}


class DraftIn(BaseModel):
    facts: str | None = Field(None, max_length=20_000)
    instructions: str | None = Field(None, max_length=20_000)  # empty: back to the ready-made ones


@router.put("/drafts/{did}")
def put_draft(did: int, body: DraftIn, ctx: Ctx = Depends(current_ctx)):
    d = _draft(ctx, did, "prepare", edit=True)
    if body.facts is not None:
        d.facts = body.facts.replace("\x00", "")
    if body.instructions is not None:
        d.instructions = body.instructions.replace("\x00", "").strip() or None
    return {"ok": True}


# ---- files for the AI -----------------------------------------------------------------------------------------------
def _from_tracker(f: TrackerNoticeFile):
    label = {"Notice": "the notice", "Order": "an order", "Reply copy": "a reply sent earlier"}.get(f.label, "a paper on the notice")
    return label, f.filename, {"storage_key": storage.again(f.storage_key), "sha256": f.sha256, "size": f.size}


def _reports(ctx: Ctx, d: Draft, n: TrackerNotice | None) -> list[dict]:
    """This app's own working papers for a GST notice, its year first."""
    if d.kind in pack.PAPER or (n and n.area != "gst") or not has_permission(ctx, d.client_id, "compliance", "view"):
        return []
    latest: dict[tuple, ReturnReco] = {}
    for r in ctx.db.scalars(select(ReturnReco).where(ReturnReco.client_id == d.client_id, ReturnReco.status.in_(("ready", "partial"))).order_by(ReturnReco.id)):
        latest[(r.org_id, r.fy, ((r.stats or {}).get("gstin") or "").upper())] = r
    out = []
    for (org, fy, g), r in sorted(latest.items(), key=lambda x: (x[0][1] not in (n.period or "") if n else False, x[0][1])):
        tail = f" {fy}" + (f" {g}" if g and g != "*" else "")
        out.append({"source": f"reco:{r.id}", "name": f"Returns vs books{tail}.xlsx", "label": f"returns compared with the books, {fy}", "from": "Annual returns, from this app"})
        if g != "*":
            out.append({"source": f"itc:{org}:{fy}:{g}", "name": f"ITC review{tail}.xlsx", "label": f"review of input tax credit, {fy}", "from": "Annual returns, from this app"})
    return out[:12]


def _files_out(ctx: Ctx, d: Draft, n: TrackerNotice | None) -> list[dict]:
    db = ctx.db
    have = {f.source: f for f in db.scalars(select(DraftFile).where(DraftFile.draft_id == d.id).order_by(DraftFile.id))}
    out = []

    def row(source: str, name: str, where: str) -> None:
        f = have.pop(source, None)
        out.append({"source": source, "id": f.id if f else None, "name": name, "from": where, "picked": bool(f and f.picked), "state": f.state if f else None,
                    "scanned": bool(f and f.scanned), "warning": f.warning if f else None, "removable": False})

    if n:
        for f in db.scalars(select(TrackerNoticeFile).where(TrackerNoticeFile.notice_id == n.id).order_by(TrackerNoticeFile.id)):
            row(f"tracker:{f.tracker_id}", f.filename, f"Work Tracker, {f.label[:1].lower() + f.label[1:]}")
    for r in _reports(ctx, d, n):
        row(r["source"], r["name"], r["from"])
    for s, f in list(have.items()):
        kind = s.split(":")[0]
        row(s, f.filename, {"client": "Client's files", "upload": "Uploaded here", "tracker": "Work Tracker, removed there since"}.get(kind, "From this app"))
        out[-1]["removable"] = kind != "tracker"
    return out


def _add(ctx: Ctx, d: Draft, source: str, label: str, filename: str, kept: dict) -> Job:
    if (ctx.db.scalar(select(func.count()).select_from(DraftFile).where(DraftFile.draft_id == d.id)) or 0) >= MAX_FILES:
        files.remove([kept["storage_key"]])
        raise HTTPException(400, f"A draft can have at most {MAX_FILES} files")
    job = Job(firm_id=d.firm_id, client_id=d.client_id, type="draft_read", created_by=ctx.user.id, message="Queued")
    ctx.db.add(job)
    ctx.db.flush()
    ctx.db.add(DraftFile(firm_id=d.firm_id, client_id=d.client_id, draft_id=d.id, source=source, label=label[:120], filename=filename[:300], job_id=job.id,
                         storage_key=kept["storage_key"], sha256=kept["sha256"], size=kept["size"]))
    ctx.db.flush()
    return job


def _run(ctx: Ctx, jobs: list[Job]) -> None:
    ids = [(j.id, j.firm_id) for j in jobs]
    ctx.db.commit()
    set_tenant(ctx.db, ctx.user.firm_id, ctx.is_platform_admin)
    for j in ids:
        enqueue(*j)


class PickIn(BaseModel):
    source: str = Field(max_length=80)
    on: bool


@router.post("/drafts/{did}/pick")
def pick(did: int, body: PickIn, ctx: Ctx = Depends(current_ctx)):
    d = _draft(ctx, did, "prepare", edit=True)
    db = ctx.db
    f = db.scalar(select(DraftFile).where(DraftFile.draft_id == d.id, DraftFile.source == body.source))
    if f:
        f.picked = body.on
        if body.on and f.state == "failed":
            job = Job(firm_id=d.firm_id, client_id=d.client_id, type="draft_read", created_by=ctx.user.id, message="Queued")
            db.add(job)
            db.flush()
            f.state, f.job_id, f.warning = "reading", job.id, None
            _run(ctx, [job])
        return {"ok": True}
    if not body.on:
        return {"ok": True}
    n = pack.notice_of(db, d)
    kind, _, rest = body.source.partition(":")
    if kind == "tracker" and n and rest.isdigit():
        t = db.scalar(select(TrackerNoticeFile).where(TrackerNoticeFile.notice_id == n.id, TrackerNoticeFile.tracker_id == int(rest)))
        if t is None:
            raise HTTPException(404, "File not found")
        got = _from_tracker(t)
    elif kind == "client" and rest.isdigit():
        p = db.get(PortalDoc, int(rest))
        if p is None or p.client_id != d.client_id or p.cleared_at:
            raise HTTPException(404, "File not found")
        got = "a paper of the client", p.filename, {"storage_key": storage.again(p.storage_key), "sha256": p.sha256, "size": p.size}
    else:
        r = next((x for x in _reports(ctx, d, n) if x["source"] == body.source), None)
        if r is None:
            raise HTTPException(404, "File not found")
        from app.api.audit import reco_excel, review_excel

        if kind == "reco":
            res = reco_excel(int(rest), ctx)
        else:
            org, fy, g = rest.split(":")
            res = review_excel(int(org), fy, g, ctx)
        got = r["label"], r["name"], files.save(d.firm_id, r["name"], bytes(res.body))
    job = _add(ctx, d, body.source, *got)
    audit(db, ctx.user, "draft.file", "draft", d.id, client_id=d.client_id, after={"file": got[1]})
    _run(ctx, [job])
    return {"ok": True}


@router.post("/drafts/{did}/upload")
async def upload(did: int, uploads: list[UploadFile] = File(...), ctx: Ctx = Depends(current_ctx)):
    d = _draft(ctx, did, "prepare", edit=True)
    good = [await files.read(u) for u in uploads[:MAX_FILES]]
    jobs = [_add(ctx, d, f"upload:{secrets.token_hex(8)}", "a paper from our records", name, files.save(d.firm_id, name, data)) for name, data in good]
    audit(ctx.db, ctx.user, "draft.file", "draft", d.id, client_id=d.client_id, after={"files": [n for n, _ in good]})
    _run(ctx, jobs)
    return {"ok": True}


@router.delete("/drafts/{did}/files/{fid}")
def remove_file(did: int, fid: int, ctx: Ctx = Depends(current_ctx)):
    """Takes a file off the draft. Where it came from, it stays."""
    d = _draft(ctx, did, "prepare", edit=True)
    f = ctx.db.get(DraftFile, fid)
    if f is None or f.draft_id != d.id:
        raise HTTPException(404, "File not found")
    key = f.storage_key
    ctx.db.delete(f)
    ctx.db.commit()
    files.remove([key])
    return {"ok": True}


@router.get("/drafts/{did}/client-files")
def client_files(did: int, q: str = "", ctx: Ctx = Depends(current_ctx)):
    d = _draft(ctx, did)
    rows = select(PortalDoc).where(PortalDoc.client_id == d.client_id, PortalDoc.cleared_at.is_(None))
    for w in q.split()[:8]:
        rows = rows.where(or_(PortalDoc.filename.icontains(w, autoescape=True), PortalDoc.title.icontains(w, autoescape=True)))
    tree = {f.id: f for f in folders.all_of(ctx.db, d.client_id)}
    return [{"id": p.id, "filename": p.filename, "size": p.size, "at": p.created_at.isoformat(),
             "where": " / ".join(folders.path_of(tree, p.folder_id)) if p.folder_id else "Sent by the client" if p.uploaded_by_portal else "Master Documents"}
            for p in ctx.db.scalars(rows.order_by(PortalDoc.id.desc()).limit(60))]


# ---- the clean copy -------------------------------------------------------------------------------------------------
@router.get("/drafts/{did}/pack")
def get_pack(did: int, ctx: Ctx = Depends(current_ctx)):
    d = _draft(ctx, did, "prepare", edit=True)
    p = pack.build(ctx.db, d)
    return {**p, "own": d.instructions, "ready_made": pack.ready_made(ctx.db, d), "cleared": bool(d.cleared and d.cleared["hash"] == p["hash"])}


class WordsIn(BaseModel):
    hide: list[str] = Field(max_length=300)
    show: list[str] = Field(max_length=300)


@router.put("/drafts/{did}/words")
def words(did: int, body: WordsIn, ctx: Ctx = Depends(current_ctx)):
    d = _draft(ctx, did, "prepare", edit=True)
    hide = [w for x in body.hide if len(w := " ".join(x.replace("\x00", "").split())[:200]) >= 2 and norm(w)]
    if len(hide) < len([x for x in body.hide if x.strip()]):
        raise HTTPException(400, "Choose at least two letters or numbers to hide")
    d.hide, d.show = list(dict.fromkeys(hide)), list(dict.fromkeys(x[:300] for x in body.show if norm(x)))
    audit(ctx.db, ctx.user, "draft.words", "draft", d.id, client_id=d.client_id, after={"hidden": len(d.hide), "shown": d.show})
    return {"ok": True}


class ClearedIn(BaseModel):
    hash: str = Field(max_length=64)


@router.post("/drafts/{did}/cleared")
def cleared(did: int, body: ClearedIn, ctx: Ctx = Depends(current_ctx)):
    """The person has read the clean copy. Kept in the audit log, since it leaves the firm next."""
    d = _draft(ctx, did, "prepare", edit=True)
    p = pack.build(ctx.db, d)
    if p["hash"] != body.hash:
        raise HTTPException(409, "The clean copy has changed since. Look at it again.")
    d.cleared = {"hash": body.hash, "by": ctx.user.id, "at": utcnow().isoformat()}
    audit(ctx.db, ctx.user, "draft.cleared_for_ai", "draft", d.id, client_id=d.client_id, after={"hash": body.hash, "papers": [x["title"] for x in p["parts"]]})
    return {"ok": True}


# ---- the answer and the reply ---------------------------------------------------------------------------------------
class AnswerIn(BaseModel):
    html: str = Field("", max_length=2_000_000)
    text: str = Field("", max_length=1_000_000)
    replace: bool = False


@router.post("/drafts/{did}/answer")
def answer(did: int, body: AnswerIn, ctx: Ctx = Depends(current_ctx)):
    """The AI's answer as pasted: details put back, split into its parts, the reply opened for editing."""
    d = _draft(ctx, did, "prepare", edit=True)
    # A chat's "Copy" button gives Markdown as plain text, sometimes wrapped as bare HTML; the text is then the better one.
    rich = re.search(r"<(?:h[1-6]|li|table|strong|b)\b", body.html, re.I)
    marks = re.search(r"(?m)^#{1,6} |^\|.*\|$|\*\*\S", body.text)
    bs = doc.blocks(body.html if rich and not marks else doc.from_text(body.text) if body.text.strip() else body.html)
    if len(doc.text_of(bs).strip()) < 40:
        raise HTTPException(400, "That is too short to be the draft. Copy the AI's full answer and paste it again.")
    if d.body.strip() and not body.replace:
        raise HTTPException(409, "There is a reply here already")
    codes = d.codes or {}
    safe = {k: {**v, "value": html.escape(v["value"], quote=False)} for k, v in codes.items()}
    parts = doc.split(bs)
    strange = restore(" ".join(doc.html_of(b) for b in parts.values()), safe)[2]
    reply, in_reply, _ = restore(doc.html_of(parts["reply"]), safe)
    plain = {k: [restore(x, codes)[0] for x in doc.lines(parts[k])] for k in ("points", "needed", "cited")}
    n = pack.notice_of(ctx.db, d)
    own = {norm(v) for v in ((n.number if n else ""), ctx.db.get(Client, d.client_id).gstin or "") if v}
    lost = [k for k, v in codes.items() if k not in in_reply and (v["kind"] == "CLIENT" or norm(v["value"]) in own)]
    d.body, d.rev = doc.clean(reply), d.rev + 1
    d.points, d.cited, d.checks = plain["points"], plain["cited"], {}
    d.needed = [{"title": x[:200], "asked": False} for x in plain["needed"]]
    d.warnings = [f"The AI wrote {c}, which is not one of our codes. Put the right detail in its place." for c in strange]
    d.warnings += [f"The reply does not mention {codes[k]['value']}. Check that it isn't needed." for k in lost]
    d.status, d.note = "drafting", None
    audit(ctx.db, ctx.user, "draft.answer", "draft", d.id, client_id=d.client_id, after={"characters": len(d.body), "unknown_codes": len(strange)})
    return {"ok": True}


class BodyIn(BaseModel):
    html: str = Field(max_length=2_000_000)
    rev: int


@router.put("/drafts/{did}/body")
def put_body(did: int, body: BodyIn, ctx: Ctx = Depends(current_ctx)):
    d = _draft(ctx, did, "prepare", edit=True)
    if body.rev != d.rev:
        raise HTTPException(409, "Someone else has changed this draft since you opened it. Copy what you typed, then open the page again.")
    new = doc.clean(body.html)
    if new != d.body:
        d.body, d.rev = new, d.rev + 1
    return {"rev": d.rev, "checks": _checks(ctx, d), "gaps": _gaps(d.body)}


class CheckIn(BaseModel):
    key: str = Field(max_length=400)
    on: bool


@router.post("/drafts/{did}/check")
def check(did: int, body: CheckIn, ctx: Ctx = Depends(current_ctx)):
    d = _draft(ctx, did, "prepare", edit=True)
    c = next((x for x in _checks(ctx, d) if x["key"] == body.key), None)
    if c is None:
        raise HTTPException(404, "This is not in the draft any more")
    now = {k: v for k, v in (d.checks or {}).items() if k != body.key}
    d.checks = {**now, body.key: {"by": ctx.user.id, "at": utcnow().isoformat()}} if body.on else now
    audit(ctx.db, ctx.user, "draft.check" if body.on else "draft.uncheck", "draft", d.id, client_id=d.client_id, after={"citation": c["label"]})
    return {"checks": _checks(ctx, d)}


class AskIn(BaseModel):
    titles: list[str] = Field(min_length=1, max_length=30)
    due_on: date | None = None


@router.post("/drafts/{did}/ask")
def ask(did: int, body: AskIn, ctx: Ctx = Depends(current_ctx)):
    """The ticked documents become requests in the client's login, for the company's admin only: a notice is not for their staff."""
    d = _draft(ctx, did, "prepare", edit=True)
    c = ctx.db.get(Client, d.client_id)
    titles = list(dict.fromkeys(" ".join(t.split())[:200] for t in body.titles if t.strip()))
    if not titles:
        raise HTTPException(400, "Choose what to ask for")
    for t in titles:
        r = PortalRequest(firm_id=c.firm_id, client_id=c.id, title=t, note="Needed for the reply to a notice", due_on=body.due_on, admin_only=True, created_by=ctx.user.id)
        ctx.db.add(r)
        ctx.db.flush()
        folders.for_request(ctx.db, c, r)
    d.needed = [{**x, "asked": x["asked"] or x["title"] in titles} for x in d.needed or []]
    audit(ctx.db, ctx.user, "portal_request.set", "client", c.id, client_id=c.id, after={"titles": titles, "draft": d.id})
    return {"asked": len(titles)}


# ---- approval -------------------------------------------------------------------------------------------------------
@router.post("/drafts/{did}/send")
def send(did: int, ctx: Ctx = Depends(current_ctx)):
    d = _draft(ctx, did, "prepare", edit=True)
    if not doc.blocks(d.body):
        raise HTTPException(400, "The draft is empty")
    d.status, d.note, d.sent_by = "review", None, ctx.user.id
    audit(ctx.db, ctx.user, "draft.send", "draft", d.id, client_id=d.client_id)
    return {"ok": True}


class BackIn(BaseModel):
    note: str = Field(max_length=2000)


@router.post("/drafts/{did}/back")
def back(did: int, body: BackIn, ctx: Ctx = Depends(current_ctx)):
    d = _draft(ctx, did, "view", edit=True)
    if not _approver(ctx, d):
        raise HTTPException(403, "Only the client's reporting partner or a firm admin can do this")
    if not body.note.strip():
        raise HTTPException(400, "Write what should be changed")
    d.status, d.note = "drafting", body.note.strip()
    audit(ctx.db, ctx.user, "draft.back", "draft", d.id, client_id=d.client_id, after={"note": d.note})
    return {"ok": True}


class ApproveIn(BaseModel):
    rev: int  # what the partner has read


@router.post("/drafts/{did}/approve")
def approve(did: int, body: ApproveIn, ctx: Ctx = Depends(current_ctx)):
    d = _draft(ctx, did, "view", edit=True)
    if not _approver(ctx, d):
        raise HTTPException(403, "Only the client's reporting partner or a firm admin can approve")
    if d.rev != body.rev:
        raise HTTPException(409, "The draft has changed since you opened it. Read it again before you approve.")
    if not doc.blocks(d.body):
        raise HTTPException(400, "The draft is empty")
    left = [c["label"] for c in _checks(ctx, d) if c["checked_by"] is None]
    if left:
        raise HTTPException(400, f"Not checked yet: {', '.join(left[:5])}{' and more' if len(left) > 5 else ''}")
    gaps = _gaps(d.body)
    if gaps:
        raise HTTPException(400, f"The draft still has: {', '.join(gaps[:5])}")
    d.status, d.note, d.approved_by, d.approved_at, d.approvals = "approved", None, ctx.user.id, utcnow(), d.approvals + 1
    audit(ctx.db, ctx.user, "draft.approve", "draft", d.id, client_id=d.client_id, after={"rev": d.rev, "approval": d.approvals})
    return {"ok": True}


@router.post("/drafts/{did}/reopen")
def reopen(did: int, ctx: Ctx = Depends(current_ctx)):
    d = _draft(ctx, did, "view", lock=True)
    if not _approver(ctx, d):
        raise HTTPException(403, "Only the client's reporting partner or a firm admin can do this")
    if d.status == "approved":
        d.status, d.approved_by, d.approved_at = "drafting", None, None
        audit(ctx.db, ctx.user, "draft.reopen", "draft", d.id, client_id=d.client_id)
    return {"ok": True}


def _name(d: Draft) -> str:
    return re.sub(r"[\\/:*?\"<>|\x00-\x1f]+", " ", d.title if d.kind in pack.PAPER else f"Reply to {d.title}").strip()[:120]


@router.get("/drafts/{did}/word")
def as_word(did: int, ctx: Ctx = Depends(current_ctx)):
    d = _draft(ctx, did)
    audit(ctx.db, ctx.user, "draft.download", "draft", d.id, client_id=d.client_id, after={"as": "word", "status": d.status})
    return _file(doc.word(doc.blocks(d.body), logo=logo.of(ctx.db.get(Client, d.client_id))), f"{_name(d)}.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@router.get("/drafts/{did}/pdf")
def as_pdf(did: int, ctx: Ctx = Depends(current_ctx)):
    d = _draft(ctx, did)
    audit(ctx.db, ctx.user, "draft.download", "draft", d.id, client_id=d.client_id, after={"as": "pdf", "status": d.status})
    return _file(doc.pdf(doc.blocks(d.body), _name(d), logo=logo.of(ctx.db.get(Client, d.client_id))), f"{_name(d)}.pdf", "application/pdf")


def _file(data: bytes, name: str, kind: str) -> Response:
    return Response(data, media_type=kind, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}", "Cache-Control": "no-store"})
