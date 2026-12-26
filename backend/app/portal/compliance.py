"""Compliance status of a client, shared by the firm's work tracker.

The tracker sends all the items of a client at once. What it asks the client for becomes a document request here,
so the client sends files the usual way and the tracker reads back what came."""

from datetime import date

from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Client, ComplianceItem, PortalDoc, PortalFolder, PortalRequest, TrackerClient, utcnow
from app.portal import folders

STATUSES = ("not_started", "wip", "data_awaited", "pending_review", "completed")


class ItemIn(BaseModel):
    task_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=200)
    period: str = Field(max_length=60)
    due_on: date
    status: str = Field(pattern=f"^({'|'.join(STATUSES)})$")
    completed_on: date | None = None
    ack_number: str | None = Field(None, max_length=60)
    reason: str | None = Field(None, max_length=500)
    ask: str | None = Field(None, max_length=200)
    ask_by: date | None = None
    admin_only: bool = False


def _has_files(db: Session, request_id: int) -> bool:
    return db.scalar(select(PortalDoc.id).where(PortalDoc.request_id == request_id).limit(1)) is not None


def accept(db: Session, r: PortalRequest) -> None:
    """The request is complete, and with it every file sent for it that isn't wanted again."""
    r.status, r.reply, r.accepted_at = "accepted", None, utcnow()
    db.execute(update(PortalDoc).where(PortalDoc.request_id == r.id, PortalDoc.status == "sent").values(status="received"))


def close_request(db: Session, item: ComplianceItem) -> None:
    """Nothing is asked any more: a request with files stays, as done; one without goes away."""
    r = db.get(PortalRequest, item.request_id) if item.request_id else None
    if r is None:
        return
    if _has_files(db, r.id):
        if r.status != "accepted":
            accept(db, r)
    else:
        item.request_id = None
        folders.forget_request(db, r)
        db.delete(r)
    db.flush()


def _ask(db: Session, item: ComplianceItem, old_ask: str | None, by: date | None) -> None:
    if not item.ask or item.status == "completed":
        close_request(db, item)
        item.ask = None  # if the task is opened again with the same ask, it is asked afresh
        return
    r = db.get(PortalRequest, item.request_id) if item.request_id else None
    if r is not None and item.ask != old_ask and _has_files(db, r.id):
        close_request(db, item)  # something else is asked now; what they sent stays with the first request
        r = None
    if r is None:
        if item.ask == old_ask and old_ask:
            return  # the firm deleted the request here; asking the same again is not wanted
        r = PortalRequest(firm_id=item.firm_id, client_id=item.client_id, status="open")
        db.add(r)
    r.title, r.note, r.due_on, r.admin_only = item.ask, f"For {item.name}, {item.period}", by, item.admin_only
    db.flush()
    f = db.scalar(select(PortalFolder).where(PortalFolder.request_id == r.id).limit(1))
    if f and f.admin_only != r.admin_only:
        folders.set_private(db, f, r.admin_only, by_firm=True)
    item.request_id = r.id


def store(db: Session, link: TrackerClient, rows: list[ItemIn]) -> None:
    have = {i.task_id: i for i in db.scalars(select(ComplianceItem).where(ComplianceItem.client_id == link.client_id))}
    for row in rows:
        i = have.pop(row.task_id, None)
        old_ask = i.ask if i else None
        if i is None:
            i = ComplianceItem(firm_id=link.firm_id, client_id=link.client_id, task_id=row.task_id)
            db.add(i)
        for k, v in row.model_dump(exclude={"task_id", "ask_by"}).items():
            setattr(i, k, v.strip() or None if isinstance(v, str) else v)
        _ask(db, i, old_ask, row.ask_by)
    for gone in have.values():
        close_request(db, gone)
        db.delete(gone)
    link.synced_at = utcnow()
    db.flush()


def forget(db: Session, link: TrackerClient) -> None:
    """The tracker stopped sharing this client. Files the client sent stay under Document requests."""
    store(db, link, [])
    db.delete(link)
    db.flush()


def state(db: Session, firm_id: int) -> dict:
    """What the tracker shows on its side: who is matched, and what came for each request."""
    links = db.execute(select(TrackerClient, Client.name).join(Client, Client.id == TrackerClient.client_id).where(TrackerClient.firm_id == firm_id))
    asked = db.execute(select(ComplianceItem.task_id, PortalRequest).join(PortalRequest, PortalRequest.id == ComplianceItem.request_id)
                       .where(ComplianceItem.firm_id == firm_id)).all()
    files: dict[int, list] = {}
    for d in db.scalars(select(PortalDoc).where(PortalDoc.request_id.in_([r.id for _, r in asked] or [0]), PortalDoc.cleared_at.is_(None)).order_by(PortalDoc.id)):
        files.setdefault(d.request_id, []).append({"id": d.id, "filename": d.filename, "size": d.size, "sent_at": d.created_at.isoformat()})
    return {"clients": [{"tracker_id": k.tracker_id, "client_id": k.client_id, "name": name} for k, name in links],
            "requests": [{"task_id": t, "status": r.status, "reply": r.reply, "files": files.get(r.id, [])} for t, r in asked]}


def for_client(db: Session, client_id: int, level: str, visible: list[PortalRequest]) -> list[dict]:
    """`stage` is what the client reads: done | review | you (waiting for them) | sent (they have sent it) | progress | new."""
    reqs = {r.id: r for r in visible}
    out = []
    for i in db.scalars(select(ComplianceItem).where(ComplianceItem.client_id == client_id).order_by(ComplianceItem.due_on, ComplianceItem.name)):
        r = reqs.get(i.request_id)
        done = i.status == "completed"
        if done or i.status == "pending_review":
            stage = "done" if done else "review"
        elif r is not None and r.status == "open":
            stage = "you"
        elif r is not None and r.status == "received":
            stage = "sent"
        else:
            stage = {"wip": "progress", "data_awaited": "progress" if r is not None else "you"}.get(i.status, "new")
        ask_shown = not done and (level == "admin" or not i.admin_only)
        out.append({"id": i.id, "name": i.name, "period": i.period, "due_on": i.due_on.isoformat(), "stage": stage,
                    "completed_on": i.completed_on.isoformat() if done and i.completed_on else None, "ack_number": i.ack_number if done else None,
                    "reason": None if done else i.reason, "ask": i.ask if ask_shown else None, "request_id": r.id if r is not None else None})
    return out
