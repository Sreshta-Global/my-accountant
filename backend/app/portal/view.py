"""What a client sees for one company. Staff's "View as client" uses the same function, so the two can't differ."""

from datetime import date, datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.storage import storage
from app.models import Client, PortalBanner, PortalDoc, PortalFolder, PortalRequest
from app.portal import compliance, folders, shares, tasks

CATEGORIES = ["Incorporation", "PAN and TAN", "GST", "MOA, AOA or LLP agreement", "Licences and registrations",
              "Digital signature", "Bank", "Filed returns", "Reports", "Other"]


def today() -> date:
    return datetime.now(ZoneInfo("Asia/Kolkata")).date()


def doc_out(d: PortalDoc) -> dict:
    return {"id": d.id, "request_id": d.request_id, "category": d.category, "title": d.title, "filename": d.filename, "size": d.size,
            "expires_on": d.expires_on.isoformat() if d.expires_on else None, "admin_only": d.admin_only,
            "from_client": d.from_client, "status": d.status, "reply": d.reply, "cleared": d.cleared_at is not None,
            "folder_id": d.folder_id, "created_at": d.created_at.isoformat()}


LATEST = 10  # files listed on a request itself; the rest are in its folder


def request_out(r: PortalRequest, docs: list[PortalDoc], count: int = 0, folder_id: int | None = None) -> dict:
    return {"id": r.id, "title": r.title, "note": r.note, "period": r.period, "due_on": r.due_on.isoformat() if r.due_on else None,
            "admin_only": r.admin_only, "status": r.status, "reply": r.reply,
            "overdue": bool(r.status == "open" and r.due_on and r.due_on < today()),
            "folder_id": folder_id, "file_count": count,
            "files": [doc_out(d) for d in docs if d.request_id == r.id]}


@lru_cache(maxsize=512)
def _shape(key: str) -> float | None:
    """Width over height, so the page can keep the right room before the picture arrives. A stored file never changes."""
    from PIL import Image

    try:
        with Image.open(storage.path(key)) as im:  # reads the header only
            w, h = im.size
            if im.getexif().get(0x0112, 1) >= 5:  # a phone's photo lying on its side
                w, h = h, w
            return round(w / h, 3)
    except (OSError, ZeroDivisionError):
        return None


def banner_out(b: PortalBanner) -> dict:
    return {"id": b.id, "title": b.title, "text": b.text, "link_url": b.link_url, "has_image": bool(b.storage_key),
            "shape": _shape(b.storage_key) if b.storage_key else None}


def banner_live(b: PortalBanner, client_id: int) -> bool:
    t = today()
    return (b.is_active and (not b.starts_on or b.starts_on <= t) and (not b.ends_on or b.ends_on >= t)
            and (not b.client_ids or client_id in b.client_ids))


def requests(db: Session, client_id: int, level: str) -> list[PortalRequest]:
    q = select(PortalRequest).where(PortalRequest.client_id == client_id)
    if level != "admin":
        q = q.where(PortalRequest.admin_only.is_(False))
    return list(db.scalars(q.order_by(PortalRequest.due_on.nulls_last(), PortalRequest.id)))


def requests_out(db: Session, reqs: list[PortalRequest]) -> list[dict]:
    """With the latest files of each, as one request can have hundreds of bills."""
    ids = [r.id for r in reqs] or [0]
    nth = func.row_number().over(partition_by=PortalDoc.request_id, order_by=PortalDoc.id.desc()).label("nth")
    latest = select(PortalDoc.id, nth).where(PortalDoc.request_id.in_(ids)).subquery()
    docs = list(db.scalars(select(PortalDoc).join(latest, latest.c.id == PortalDoc.id).where(latest.c.nth <= LATEST).order_by(PortalDoc.id)))
    count = dict(db.execute(select(PortalDoc.request_id, func.count()).where(PortalDoc.request_id.in_(ids)).group_by(PortalDoc.request_id)).all())
    folder = dict(db.execute(select(PortalFolder.request_id, PortalFolder.id).where(PortalFolder.request_id.in_(ids))).all())
    return [request_out(r, docs, count.get(r.id, 0), folder.get(r.id)) for r in reqs]


def company_folder(db: Session, client_id: int, level: str) -> list[dict]:
    """What the firm keeps there for the client. The client's own files are elsewhere: in their folders."""
    q = select(PortalDoc).where(PortalDoc.client_id == client_id, PortalDoc.request_id.is_(None), PortalDoc.folder_id.is_(None))
    if level != "admin":
        q = q.where(PortalDoc.admin_only.is_(False))
    shared = shares.until(db, client_id)
    return [{**doc_out(d), "shared_until": shared.get(d.id)} for d in db.scalars(q.order_by(PortalDoc.category, PortalDoc.title, PortalDoc.id))]


def home(db: Session, c: Client, level: str, user_id: int | None = None) -> dict:
    from app.registration import service as registration  # it uses today() from here

    reqs = requests(db, c.id, level)
    banners = db.scalars(select(PortalBanner).where(PortalBanner.firm_id == c.firm_id).order_by(PortalBanner.position, PortalBanner.id))
    return {"client": {"id": c.id, "name": c.name}, "level": level,
            "banners": [banner_out(b) for b in banners if banner_live(b, c.id)],
            "compliance": compliance.for_client(db, c.id, level, reqs),
            "tasks_on": tasks.is_on(db, c.id), "tasks": tasks.for_client(db, c.id, level, user_id),
            "requests": requests_out(db, reqs), "folders": folders.tree(db, c.id, level),
            "folder": company_folder(db, c.id, level),
            "registrations": registration.for_client(db, c.id) if level == "admin" else []}


def banner_image(b: PortalBanner | None) -> Response:
    if b is None or not b.storage_key:
        raise HTTPException(404, "Not found")
    p = storage.path(b.storage_key)
    if not p.exists():
        raise HTTPException(404, "Not found")
    kind = {".png": "image/png", ".webp": "image/webp"}.get(p.suffix, "image/jpeg")
    return Response(p.read_bytes(), media_type=kind, headers={"Cache-Control": "private, max-age=300"})
