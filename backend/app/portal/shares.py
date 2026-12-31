"""Sharing one master document by a link, for WhatsApp or email. Anyone with the link can open that file until it ends.

The key travels after the # of the address and then in a request's body, so it is in no server log, and the previews that
WhatsApp and mail programs make of a link see an empty page, not the document."""

import hashlib
import secrets
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.db import set_tenant
from app.models import PortalDoc, PortalShare, utcnow

DAYS = 7


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def is_master(d: PortalDoc) -> bool:
    return d.folder_id is None and d.request_id is None


def make(db: Session, d: PortalDoc, **by) -> dict:
    if not is_master(d):
        raise HTTPException(400, "Only Master Documents can be shared")
    key = secrets.token_urlsafe(32)
    s = PortalShare(firm_id=d.firm_id, client_id=d.client_id, doc_id=d.id, key_hash=_hash(key), expires_at=utcnow() + timedelta(days=DAYS), **by)
    db.add(s)
    db.flush()
    return {"key": key, "until": s.expires_at.isoformat()}


def stop(db: Session, d: PortalDoc) -> int:
    """Every link to the document stops at once."""
    return db.execute(delete(PortalShare).where(PortalShare.doc_id == d.id)).rowcount


def until(db: Session, client_id: int) -> dict[int, str]:
    """Which documents can be opened by a link now, and till when."""
    rows = db.execute(select(PortalShare.doc_id, func.max(PortalShare.expires_at)).where(PortalShare.client_id == client_id, PortalShare.expires_at > utcnow())
                      .group_by(PortalShare.doc_id))
    return {i: t.isoformat() for i, t in rows}


def opened(db: Session, key: str) -> tuple[PortalShare, PortalDoc]:
    set_tenant(db, None, True)  # the key says which firm
    s = db.scalar(select(PortalShare).where(PortalShare.key_hash == _hash(key)))
    if s is None or s.expires_at <= utcnow():
        raise HTTPException(410, "This link has ended. Ask the person who sent it for a new one.")
    set_tenant(db, s.firm_id)
    return s, db.get(PortalDoc, s.doc_id)
