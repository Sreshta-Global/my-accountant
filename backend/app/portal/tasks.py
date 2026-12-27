"""Tasks a client creates. The firm's work tracker picks them up, makes its one-time tasks, and sends their status back."""

from datetime import date

from fastapi import HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Client, ClientTask, ClientTaskFile, PortalAccess, TrackerClient
from app.portal import files, folders
from app.portal.compliance import STATUSES

GONE = ("cancelled", "closed")  # by the client | by the firm
MAX_OPEN = 50  # of one client
MAX_FILES = 20  # of one task
STAGE = {"sent": "sent", "not_started": "new", "wip": "progress", "data_awaited": "you", "pending_review": "review", "completed": "done",
         "cancelling": "cancelled", "cancelled": "cancelled", "closed": "closed"}


def is_on(db: Session, client_id: int) -> bool:
    """Only for a client the tracker shares: for others nobody would see the task."""
    return db.scalar(select(TrackerClient.id).where(TrackerClient.client_id == client_id)) is not None


def mine(t: ClientTask, level: str, user_id: int) -> bool:
    return level == "admin" or t.created_by_portal == user_id


def for_client(db: Session, client_id: int, level: str, user_id: int | None = None) -> list[dict]:
    """The company's admin sees every task, others the ones they made. Without a user_id it is the firm looking at what such a person sees."""
    q = select(ClientTask).where(ClientTask.client_id == client_id)
    if level != "admin":
        staff = select(PortalAccess.portal_user_id).where(PortalAccess.client_id == client_id, PortalAccess.level != "admin")
        q = q.where(ClientTask.created_by_portal == user_id if user_id else ClientTask.created_by_portal.in_(staff))
    rows = list(db.scalars(q.order_by(ClientTask.id.desc())))
    sent = _files(db, rows)
    return [{"id": t.id, "title": t.title, "details": t.details, "due_on": t.due_on.isoformat(), "stage": STAGE[t.status], "note": t.note,
             "ref_number": t.ref_number, "completed_on": t.completed_on.isoformat() if t.completed_on else None,
             "created_at": t.created_at.isoformat(), "files": sent.get(t.id, [])} for t in rows]


def _files(db: Session, rows: list[ClientTask]) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    for f in db.scalars(select(ClientTaskFile).where(ClientTaskFile.task_id.in_([t.id for t in rows] or [0])).order_by(ClientTaskFile.id)):
        out.setdefault(f.task_id, []).append({"id": f.id, "filename": f.filename, "size": f.size, "sent_at": f.created_at.isoformat()})
    return out


def _text(v: str) -> str:
    """Without control characters, which a spreadsheet or the tracker can't hold."""
    lines = "".join(ch for ch in v.replace("\r\n", "\n") if ch == "\n" or ch.isprintable()).split("\n")
    return "\n".join(" ".join(x.split()) for x in lines).strip()


async def create(db: Session, c: Client, user_id: int, title: str, details: str, due_on: date, today: date, uploads: list[UploadFile]) -> ClientTask:
    title, details = _text(title).replace("\n", " "), _text(details)
    if not title:
        raise HTTPException(400, "Write what you need")
    if len(title) > 200:
        raise HTTPException(400, "Keep what you need short, and write the rest in the details")
    if len(details) > 1000:
        raise HTTPException(400, "The details are too long (1,000 characters at most)")
    if not today <= due_on <= today.replace(year=today.year + 2, day=min(today.day, 28)):
        raise HTTPException(400, "Choose a date from today onwards")
    if not is_on(db, c.id):
        raise HTTPException(409, "Tasks are not switched on for your company. Please ask your accountant.")
    db.execute(select(Client.id).where(Client.id == c.id).with_for_update())  # so that two at once can't pass the limit
    waiting = db.scalar(select(func.count()).select_from(ClientTask).where(ClientTask.client_id == c.id, ClientTask.status.not_in((*GONE, "completed"))))
    if waiting >= MAX_OPEN:
        raise HTTPException(400, f"There are {waiting} open tasks already. Please talk to your accountant.")
    good = await _read(uploads, 0)
    t = ClientTask(firm_id=c.firm_id, client_id=c.id, title=title, details=details or None, due_on=due_on, created_by_portal=user_id)
    db.add(t)
    db.flush()
    _keep(db, t, good)
    return t


async def _read(uploads: list[UploadFile], have: int) -> list[tuple[str, bytes]]:
    if have + len(uploads) > MAX_FILES:
        raise HTTPException(400, f"A task holds at most {MAX_FILES} files. Send the rest in Documents.")
    if uploads and folders.full():
        raise HTTPException(507, "We can't take more files just now. Please tell your accountant that the storage is full.")
    return [await files.read(u) for u in uploads]


def _keep(db: Session, t: ClientTask, good: list[tuple[str, bytes]]) -> int:
    seen = set(db.scalars(select(ClientTaskFile.sha256).where(ClientTaskFile.task_id == t.id)))
    added = 0
    for name, data in good:
        kept = files.save(t.firm_id, name, data)
        if kept["sha256"] in seen:
            files.remove([kept["storage_key"]])
            continue
        seen.add(kept["sha256"])
        db.add(ClientTaskFile(firm_id=t.firm_id, client_id=t.client_id, task_id=t.id, **kept))
        added += 1
    db.flush()
    return added


async def add_files(db: Session, t: ClientTask, uploads: list[UploadFile]) -> int:
    if t.status in (*GONE, "cancelling", "completed"):
        raise HTTPException(409, "This task is closed. Create a new task instead.")
    have = db.scalar(select(func.count()).select_from(ClientTaskFile).where(ClientTaskFile.task_id == t.id))
    return _keep(db, t, await _read(uploads, have))


def cancel(db: Session, t: ClientTask) -> None:
    """The tracker has the last word, as someone there may have started a moment ago."""
    if t.status not in ("sent", "not_started"):
        raise HTTPException(409, "Your accountant has already started on this. Please talk to them.")
    t.status = "cancelling" if is_on(db, t.client_id) else "cancelled"
    db.flush()


# ---- with the tracker ------------------------------------------------------------------------------------------------
def for_tracker(db: Session, firm_id: int) -> list[dict]:
    """Every task still open or just cancelled. The tracker knows by the id which ones it has."""
    rows = list(db.execute(select(ClientTask, TrackerClient.tracker_id).join(TrackerClient, TrackerClient.client_id == ClientTask.client_id)
                           .where(ClientTask.firm_id == firm_id, ClientTask.status.not_in((*GONE, "completed"))).order_by(ClientTask.id)))
    sent = _files(db, [t for t, _ in rows])
    return [{"id": t.id, "client": tid, "title": t.title, "details": t.details, "due_on": t.due_on.isoformat(), "cancelled": t.status == "cancelling",
             "files": sent.get(t.id, [])} for t, tid in rows]


class TaskStatusIn(BaseModel):
    id: int = Field(gt=0)
    status: str = Field(pattern=f"^({'|'.join((*STATUSES, *GONE))})$")
    due_on: date | None = None
    note: str | None = Field(None, max_length=500)
    ref_number: str | None = Field(None, max_length=80)
    completed_on: date | None = None


def store(db: Session, firm_id: int, rows: list[TaskStatusIn]) -> None:
    for r in rows:
        t = db.scalar(select(ClientTask).where(ClientTask.id == r.id, ClientTask.firm_id == firm_id).with_for_update())
        if t is None or (t.status == "cancelling" and r.status == "not_started"):
            continue  # it hasn't seen the cancelling yet
        t.status = r.status
        if r.status in GONE:
            continue
        done = r.status == "completed"
        t.due_on, t.note = r.due_on or t.due_on, (r.note or "").strip() or None
        t.ref_number, t.completed_on = (r.ref_number, r.completed_on) if done else (None, None)
    db.flush()
