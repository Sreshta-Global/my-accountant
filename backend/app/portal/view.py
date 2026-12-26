"""What a client sees for one company. Staff's "View as client" uses the same function, so the two can't differ."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.storage import storage
from app.models import Client, PortalBanner, PortalDoc, PortalRequest
from app.portal import compliance

CATEGORIES = ["Incorporation", "PAN and TAN", "GST", "MOA, AOA or LLP agreement", "Licences and registrations",
              "Digital signature", "Bank", "Filed returns", "Reports", "Other"]


def today() -> date:
    return datetime.now(ZoneInfo("Asia/Kolkata")).date()


def doc_out(d: PortalDoc) -> dict:
    return {"id": d.id, "request_id": d.request_id, "category": d.category, "title": d.title, "filename": d.filename, "size": d.size,
            "expires_on": d.expires_on.isoformat() if d.expires_on else None, "admin_only": d.admin_only,
            "from_client": d.uploaded_by_portal is not None, "created_at": d.created_at.isoformat()}


def request_out(r: PortalRequest, docs: list[PortalDoc]) -> dict:
    return {"id": r.id, "title": r.title, "note": r.note, "period": r.period, "due_on": r.due_on.isoformat() if r.due_on else None,
            "admin_only": r.admin_only, "status": r.status, "reply": r.reply,
            "overdue": bool(r.status == "open" and r.due_on and r.due_on < today()),
            "files": [doc_out(d) for d in docs if d.request_id == r.id]}


def banner_out(b: PortalBanner) -> dict:
    return {"id": b.id, "title": b.title, "text": b.text, "link_url": b.link_url, "has_image": bool(b.storage_key)}


def banner_live(b: PortalBanner, client_id: int) -> bool:
    t = today()
    return (b.is_active and (not b.starts_on or b.starts_on <= t) and (not b.ends_on or b.ends_on >= t)
            and (not b.client_ids or client_id in b.client_ids))


def requests_and_docs(db: Session, client_id: int, level: str) -> tuple[list[PortalRequest], list[PortalDoc]]:
    rq = select(PortalRequest).where(PortalRequest.client_id == client_id)
    dq = select(PortalDoc).where(PortalDoc.client_id == client_id)
    if level != "admin":
        rq = rq.where(PortalRequest.admin_only.is_(False))
        dq = dq.where(PortalDoc.admin_only.is_(False))
    return (list(db.scalars(rq.order_by(PortalRequest.due_on.nulls_last(), PortalRequest.id))),
            list(db.scalars(dq.order_by(PortalDoc.category, PortalDoc.title, PortalDoc.id))))


def home(db: Session, c: Client, level: str) -> dict:
    reqs, docs = requests_and_docs(db, c.id, level)
    banners = db.scalars(select(PortalBanner).where(PortalBanner.firm_id == c.firm_id).order_by(PortalBanner.position, PortalBanner.id))
    return {"client": {"id": c.id, "name": c.name}, "level": level,
            "banners": [banner_out(b) for b in banners if banner_live(b, c.id)],
            "compliance": compliance.for_client(db, c.id, level, reqs),
            "requests": [request_out(r, docs) for r in reqs],
            "folder": [doc_out(d) for d in docs if d.request_id is None]}


def banner_image(b: PortalBanner | None) -> Response:
    if b is None or not b.storage_key:
        raise HTTPException(404, "Not found")
    p = storage.path(b.storage_key)
    if not p.exists():
        raise HTTPException(404, "Not found")
    kind = {".png": "image/png", ".webp": "image/webp"}.get(p.suffix, "image/jpeg")
    return Response(p.read_bytes(), media_type=kind, headers={"Cache-Control": "private, max-age=300"})
