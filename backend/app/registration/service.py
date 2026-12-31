"""One registration: its checklist, where it stands, and what is given to staff, to the client and to the work tracker."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.crypto import decrypt, encrypt
from app.core.db import set_tenant
from app.models import Client, Draft, DraftFile, Job, RegFile, RegItem, Registration, RegRemoved, RegRules, RegTrackerFile, TrackerClient, utcnow
from app.portal import files
from app.portal.view import today
from app.registration import form, letters, rules

MAX_FILES = 12  # of one item
OTP_MINUTES = 10
NOW = {"details": "Getting details", "documents": "Documents", "ready": "Ready to register", "applied": "Applied", "query": "Query from GST", "done": "GSTIN received", "closed": "Closed"}


# ---- the rules ------------------------------------------------------------------------------------------------------
def rules_of(db: Session, firm_id: int) -> dict:
    r = db.scalar(select(RegRules).where(RegRules.firm_id == firm_id))
    checked = max(x for x in (r.checked_on if r else None, rules.CHECKED_ON) if x)
    return {"items": r.items if r and r.items is not None else rules.DEFAULTS, "own": bool(r and r.items is not None), "noc": (r and r.noc) or letters.NOC,
            "undertaking": (r and r.undertaking) or letters.UNDERTAKING, "basis": (r and r.basis) or rules.BASIS, "checked_on": checked,
            "checked_by": r.checked_by if r and r.checked_on == checked else None, "check_due": checked + timedelta(days=rules.CHECK_EVERY), "rev": r.rev if r else 0}


# ---- the checklist --------------------------------------------------------------------------------------------------
def items_of(db: Session, r: Registration) -> list[RegItem]:
    return list(db.scalars(select(RegItem).where(RegItem.registration_id == r.id).order_by(RegItem.position, RegItem.id)))


def files_of(db: Session, items: list[RegItem]) -> dict[int, list[RegFile]]:
    out: dict[int, list[RegFile]] = {}
    for f in db.scalars(select(RegFile).where(RegFile.item_id.in_([i.id for i in items] or [0])).order_by(RegFile.id)):
        out.setdefault(f.item_id, []).append(f)
    return out


FIELDS = ("name", "help", "must", "private", "photo", "upload", "look")


def sync(db: Session, r: Registration, items: list[dict]) -> None:
    """Brings the checklist in line with the answers and the rules of today. What a file has come for is kept, marked as not needed."""
    want = rules.wanted(items, r.details, today())
    have = {i.key: i for i in items_of(db, r)}
    got = files_of(db, list(have.values()))
    for n, w in enumerate(want):
        i = have.pop(w["key"], None)
        if i is None:
            db.add(RegItem(firm_id=r.firm_id, client_id=r.client_id, registration_id=r.id, position=n, **w))
            continue
        i.position, i.off, i.paper, i.person = n, False, w["paper"], w["person"]
        for k in FIELDS:
            setattr(i, k, w[k])
    for i in have.values():
        if i.key.startswith("own:"):
            i.position = 500
        elif got.get(i.id):
            i.off = True
        else:
            db.delete(i)
    db.flush()


def changed(r: Registration, items: list[RegItem], now: list[dict]) -> dict | None:
    """What the rules ask for now and did not when this list was made."""
    if not r.confirmed_at or r.arn or r.closed_at:
        return None
    want = {w["key"]: w for w in rules.wanted(now, r.details, today())}
    have = {i.key: i for i in items if not i.key.startswith("own:") and not i.off}
    new, gone = [w["name"] for k, w in want.items() if k not in have], [i.name for k, i in have.items() if k not in want]
    other = [w["name"] for k, w in want.items() if k in have and any((getattr(have[k], f) or None) != (w[f] or None) for f in ("name", "help", "must"))]
    return {"new": new, "gone": gone, "other": other} if new or gone or other else None


def stage(r: Registration, items: list[RegItem]) -> str:
    if r.closed_at:
        return "closed"
    if r.gstin:
        return "done"
    if r.query_on and not r.replied_on:
        return "query"
    if r.arn:
        return "applied"
    if not r.confirmed_at:
        return "details"
    return "documents" if form.gaps(r.details) or any(i.must and not i.off and i.status != "ok" for i in items) else "ready"


def counted(items: list[RegItem]) -> tuple[int, int]:
    need = [i for i in items if i.must and not i.off]
    return sum(i.status == "ok" for i in need), len(need)


def working_days(start: date, n: int) -> date:
    """Without Saturdays and Sundays. Holidays are not known here."""
    d = start
    while n:
        d += timedelta(days=1)
        n -= d.weekday() < 5
    return d


def dates(r: Registration) -> dict:
    return {"trn_until": r.trn_on + timedelta(days=15) if r.trn_on and not r.arn else None,
            "reply_by": working_days(r.query_on, 7) if r.query_on and not r.replied_on else None,
            "bank_by": r.gstin_on + timedelta(days=30) if r.gstin_on and not r.bank_added_on else None}


def next_step(r: Registration, items: list[RegItem]) -> str:
    st, d = stage(r, items), dates(r)
    if st == "closed":
        return r.closed_note or "Closed"
    if st == "details":
        return "Check the client's answers" if r.answered_at else "Waiting for the client's answers" if r.open_to_client else "Fill in the details"
    if st == "documents":
        ok, n = counted(items)
        if ok == n:
            n = len(form.gaps(r.details))
            return "1 answer is still open in Details" if n == 1 else f"{n} answers are still open in Details"
        look = sum(i.status == "check" and not i.off for i in items)
        return f"{look} to look at, {ok} of {n} ready" if look else f"{ok} of {n} documents are ready"
    if st == "ready":
        return f"TRN is valid till {d['trn_until']:%d-%m-%Y}" if d["trn_until"] else "Apply on the GST portal"
    if st == "query":
        return f"Reply by {d['reply_by']:%d-%m-%Y}"
    if st == "applied":
        return f"Reply sent on {r.replied_on:%d-%m-%Y}" if r.replied_on else f"ARN received {r.arn_on:%d-%m-%Y}" if r.arn_on else "ARN received"
    return f"Add bank details by {d['bank_by']:%d-%m-%Y}" if d["bank_by"] else "Finished"


def about(d: dict) -> str:
    return ", ".join(x for x in (form.ENTITIES.get(d.get("entity") or ""), d.get("state")) if x)


# ---- files ----------------------------------------------------------------------------------------------------------
def keep(db: Session, i: RegItem, name: str, kept: dict, **by) -> RegFile | None:
    """A file on an item, to be read next. The same file twice is kept once."""
    rows = list(db.execute(select(RegFile.sha256, RegFile.tracker_file_id).where(RegFile.item_id == i.id)))
    if any(kept["sha256"] == a if kept["storage_key"] else by["tracker_file_id"] == b for a, b in rows):
        files.remove([kept["storage_key"]])
        return None
    if len(rows) >= MAX_FILES:
        files.remove([kept["storage_key"]])
        raise HTTPException(400, f"At most {MAX_FILES} files can be kept for one document")
    f = RegFile(firm_id=i.firm_id, client_id=i.client_id, item_id=i.id, filename=name[:300], storage_key=kept["storage_key"], sha256=kept["sha256"], size=kept["size"], **by)
    db.add(f)
    i.status, i.reply, i.checked_by, i.checked_at = "check", None, None, None
    db.flush()
    return f


def drop(db: Session, i: RegItem, f: RegFile) -> str | None:
    """Takes the file away; the caller removes it from the disk after saving."""
    db.delete(f)
    db.flush()
    if not db.scalar(select(func.count()).select_from(RegFile).where(RegFile.item_id == i.id)):
        i.status = "again" if i.reply else "missing"
    return f.storage_key


def remove(db: Session, r: Registration) -> list[str | None]:
    """The registration with its papers and the letters drafted for it. The caller removes the returned files after saving.
    Nothing is touched in the work tracker."""
    items = [i.id for i in items_of(db, r)] or [0]
    drafts = [d for d in db.scalars(select(RegItem.draft_id).where(RegItem.id.in_(items))) if d] or [0]
    keys = [*db.scalars(select(RegFile.storage_key).where(RegFile.item_id.in_(items))), *db.scalars(select(DraftFile.storage_key).where(DraftFile.draft_id.in_(drafts)))]
    db.add(RegRemoved(firm_id=r.firm_id, registration_id=r.id, tracker_id=r.tracker_id))
    for t, where in ((RegFile, RegFile.item_id.in_(items)), (RegTrackerFile, RegTrackerFile.registration_id == r.id), (RegItem, RegItem.id.in_(items)), (DraftFile, DraftFile.draft_id.in_(drafts)), (Draft, Draft.id.in_(drafts))):
        db.execute(delete(t).where(where))
    db.delete(r)
    db.flush()
    return keys


def letter(db: Session, r: Registration, i: RegItem) -> dict | None:
    """The text to be signed: {"html", "lost"}, or None while it is still being written."""
    if i.paper in ("noc", "undertaking"):
        html, lost = letters.fill(rules_of(db, r.firm_id)[i.paper], r.details, today())
        return {"html": html, "lost": lost}
    d = db.get(Draft, i.draft_id) if i.draft_id else None
    return {"html": d.body, "lost": []} if d and d.status == "approved" else None


# ---- one-time passwords ---------------------------------------------------------------------------------------------
def otp(r: Registration) -> dict | None:
    """What was asked for, and the codes that have come. Nothing after the ten minutes."""
    if not r.otp_wanted or not r.otp_until or r.otp_until <= utcnow():
        return None
    return {"wanted": r.otp_wanted, "until": r.otp_until.isoformat(), "mobile": decrypt(r.otp_mobile) if r.otp_mobile else None, "email": decrypt(r.otp_email) if r.otp_email else None}


def otp_ask(r: Registration, wanted: str) -> None:
    r.otp_wanted, r.otp_mobile, r.otp_email, r.otp_until = wanted, None, None, utcnow() + timedelta(minutes=OTP_MINUTES)


def otp_give(r: Registration, mobile: str, email: str) -> None:
    if otp(r) is None:
        raise HTTPException(409, "This request has ended. Your accountant will ask again.")
    for key, v in (("mobile", mobile), ("email", email)):
        v = "".join(v.split())
        if v and r.otp_wanted in (key, "both"):
            if not v.isdigit() or not 4 <= len(v) <= 8:
                raise HTTPException(400, "Type the numbers of the code only")
            setattr(r, f"otp_{key}", encrypt(v))


def otp_clear(r: Registration) -> None:
    r.otp_wanted = r.otp_mobile = r.otp_email = r.otp_until = None


def otp_sweep(db: Session) -> None:
    set_tenant(db, None, True)
    db.execute(update(Registration).where(Registration.otp_until <= utcnow()).values(otp_wanted=None, otp_mobile=None, otp_email=None, otp_until=None))


# ---- what the client sees -------------------------------------------------------------------------------------------
def for_client(db: Session, client_id: int) -> list[dict]:
    """The short version, for the client's home page. For the company's admin only."""
    out = []
    for r in db.scalars(select(Registration).where(Registration.client_id == client_id, Registration.closed_at.is_(None)).order_by(Registration.id.desc())):
        items = items_of(db, r)
        out.append({"id": r.id, "title": title(r), "todo": len(todo(r, items)), "otp": otp(r) is not None and not _otp_given(r), "stage": client_stage(r, items), "gstin": r.gstin})
    return out


def _otp_given(r: Registration) -> bool:
    return not ((r.otp_wanted in ("mobile", "both") and not r.otp_mobile) or (r.otp_wanted in ("email", "both") and not r.otp_email))


def title(r: Registration) -> str:
    return f"GST registration{', ' + r.details['state'] if r.details.get('state') else ''}"


def client_stage(r: Registration, items: list[RegItem]) -> int:
    """0 details, 1 documents, 2 applied, 3 registered."""
    return {"details": 0, "documents": 1, "ready": 1, "applied": 2, "query": 2, "done": 3, "closed": 0}[stage(r, items)]


def shown(r: Registration, items: list[RegItem]) -> list[RegItem]:
    return [i for i in items if not i.off and (r.list_sent_at if not i.paper else i.sent_at)]


def todo(r: Registration, items: list[RegItem]) -> list[str]:
    if r.arn or r.gstin:
        return []
    out = ["Answer the questions"] if r.open_to_client and not r.answered_at else []
    return out + [i.name for i in shown(r, items) if i.status in ("missing", "again") and (i.must or i.status == "again")]


def client_view(db: Session, r: Registration) -> dict:
    items = items_of(db, r)
    got = files_of(db, items)
    o = otp(r)
    return {"id": r.id, "title": title(r), "stage": client_stage(r, items), "todo": todo(r, items), "needed_by": _iso(r.needed_by),
            "questions": {"details": r.details, "rev": r.rev, "answered": r.answered_at is not None} if r.open_to_client else None,
            "otp": {"wanted": o["wanted"], "until": o["until"], "mobile": bool(o["mobile"]), "email": bool(o["email"])} if o else None,
            "items": [{"id": i.id, "name": i.name, "help": i.help, "must": i.must, "photo": i.photo, "paper": i.paper, "status": i.status, "reply": i.reply,
                       "files": [{"id": f.id, "filename": f.filename, "size": f.size} for f in got.get(i.id, [])]} for i in shown(r, items)],
            "arn": r.arn, "arn_on": _iso(r.arn_on), "gstin": r.gstin}


def _iso(v: date | datetime | None) -> str | None:
    return v.isoformat() if v else None


# ---- with the work tracker ------------------------------------------------------------------------------------------
def for_tracker(db: Session, firm_id: int) -> dict:
    """How far each of its registrations is here, and the ones started here that it doesn't have yet."""
    from app.api.auth import client_pan

    from app.registration import sort

    known, new = [], []
    link = dict(db.execute(select(TrackerClient.client_id, TrackerClient.tracker_id).where(TrackerClient.firm_id == firm_id)).all())
    for r in db.scalars(select(Registration).where(Registration.firm_id == firm_id).order_by(Registration.id)):
        items = items_of(db, r)
        st = stage(r, items)
        if r.tracker_id is None:
            if st not in ("closed", "done"):
                new.append({"id": r.id, "client": link.get(r.client_id), "pan": client_pan(db.get(Client, r.client_id)), "needed_by": _iso(r.needed_by),
                            "from_client": r.source == "client"})
            continue
        known.append({"tracker_id": r.tracker_id, "id": r.id, "stage": st, "now": NOW[st], "next": next_step(r, items)[:300], "arn": r.arn, "gstin": r.gstin,
                      "held": sort.held(db, r, items)})
    for g in db.scalars(select(RegRemoved).where(RegRemoved.firm_id == firm_id, RegRemoved.tracker_id.is_not(None)).order_by(RegRemoved.id)):
        known.append({"tracker_id": g.tracker_id, "id": g.registration_id, "stage": "closed", "now": "Deleted in My Accountant", "next": "press New registration there to start again", "arn": None, "gstin": None, "held": []})  # its files are free again
    return {"known": known, "new": new}


class TrackerRegFileIn(BaseModel):
    id: int = Field(gt=0)
    label: str = Field(max_length=200)  # the document it is attached to there
    filename: str = Field(max_length=300)
    size: int = Field(ge=0)
    key: str = Field(min_length=20, max_length=200)  # opens this one file there


class TrackerRegIn(BaseModel):
    id: int = Field(gt=0)
    expected: date | None = None
    status: str = Field(max_length=20)
    handler: str | None = Field(None, max_length=120)
    arn: str | None = Field(None, max_length=80)
    number: str | None = Field(None, max_length=80)
    started_here: int | None = None  # the registration here that it was made for
    files: list[TrackerRegFileIn] | None = Field(None, max_length=300)  # None: a tracker that doesn't say


class TrackerRegClientIn(BaseModel):
    id: int = Field(gt=0)
    pan: str | None = Field(None, max_length=12)
    registrations: list[TrackerRegIn] = Field(max_length=200)


def store(db: Session, firm_id: int, rows: list[TrackerRegClientIn]) -> tuple[dict, list[Job]]:
    """The tracker's GST registrations. Its clients are matched as they are linked, or by the same PAN; none is ever added.
    Also the jobs for the files that came with them, to be started after saving."""
    from app.api.auth import client_pan
    from app.api.registration import begin
    from app.registration import sort

    by_pan: dict[str, list[Client]] = {}
    for c in db.scalars(select(Client).where(Client.firm_id == firm_id)):
        if client_pan(c):
            by_pan.setdefault(client_pan(c), []).append(c)
    link = dict(db.execute(select(TrackerClient.tracker_id, TrackerClient.client_id).where(TrackerClient.firm_id == firm_id)).all())
    gone = list(db.scalars(select(RegRemoved).where(RegRemoved.firm_id == firm_id)))
    here, jobs = {}, []
    for row in rows:
        same = by_pan.get((row.pan or "").strip().upper(), [])
        c = db.get(Client, link[row.id]) if row.id in link else same[0] if len(same) == 1 else None
        for x in row.registrations:
            was = next((g for g in gone if g.tracker_id == x.id or x.started_here and g.registration_id == x.started_here), None)
            if was:  # a person deleted it here
                was.tracker_id = was.tracker_id or x.id
                continue
            r = db.scalar(select(Registration).where(Registration.firm_id == firm_id, Registration.tracker_id == x.id))
            if r is None and x.started_here:
                r = db.scalar(select(Registration).where(Registration.firm_id == firm_id, Registration.id == x.started_here, Registration.tracker_id.is_(None)))
            if r is None and c is not None and x.status != "completed":  # those finished before are not brought in
                r = begin(db, c, source="tracker")
            if r is None:
                continue
            r.tracker_id, r.tracker_handler = x.id, x.handler
            r.needed_by = x.expected or r.needed_by
            arn, number = (re.sub(r"\s", "", v or "").upper() for v in (x.arn, x.number))
            if not r.arn and r.confirmed_at and re.fullmatch(r"[A-Z0-9]{15}", arn):
                r.arn, r.arn_on = arn, today()
            if not r.gstin and re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]", number):
                r.gstin, r.gstin_on = number, today()
            db.flush()
            here[x.id] = r.id
            if x.files is not None:
                jobs += sort.arrive(db, r, x.files)
    return {"here": here}, jobs
