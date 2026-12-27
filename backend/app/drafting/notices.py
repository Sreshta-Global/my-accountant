"""The notices the work tracker sends, and the approved replies it takes back."""

from __future__ import annotations

import base64
import binascii
import re
from datetime import date
from decimal import Decimal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import client_pan
from app.models import Client, Draft, TrackerClient, TrackerNotice, TrackerNoticeFile
from app.portal import files

FILES_A_ROUND = 25


class KnownIn(BaseModel):
    name: str = Field(max_length=200)
    gstins: list[str] = Field([], max_length=60)
    pan: str | None = Field(None, max_length=12)
    tan: str | None = Field(None, max_length=12)
    cin: str | None = Field(None, max_length=30)
    address: str | None = Field(None, max_length=1000)
    person: str | None = Field(None, max_length=200)
    mobile: str | None = Field(None, max_length=60)
    email: str | None = Field(None, max_length=254)


class FileIn(BaseModel):
    id: int
    label: str = Field(max_length=60)
    filename: str = Field(max_length=300)


class NoticeIn(BaseModel):
    id: int
    act: str = Field(max_length=200)
    name: str = Field(max_length=200)
    number: str = Field(max_length=200)
    dated: date
    due_on: date
    period: str | None = Field(None, max_length=120)
    authority: str = Field(max_length=300)
    amount: Decimal | None = Field(None, max_digits=18, decimal_places=2)
    status: str = Field(max_length=20)
    handler: str | None = Field(None, max_length=200)
    files: list[FileIn] = Field([], max_length=200)


class NoticeClientIn(BaseModel):
    id: int
    pan: str | None = Field(None, max_length=12)
    known: KnownIn
    notices: list[NoticeIn] = Field(max_length=1000)


def area_of(act: str) -> str:
    if re.search(r"\b[CSKIU]?T?GST\b|goods and services", act, re.I):
        return "gst"
    if re.search(r"income[- ]tax", act, re.I):
        return "income_tax"
    return "roc" if re.search(r"\bcompanies act|\bLLP\b|limited liability", act, re.I) else "other"


def store(db: Session, firm_id: int, rows: list[NoticeClientIn]) -> dict:
    """All the notices the tracker has. What it no longer has goes from here too; replies written here stay.
    Returns the client each tracker client is here, and the files still wanted."""
    links = {k.tracker_id: k.client_id for k in db.scalars(select(TrackerClient).where(TrackerClient.firm_id == firm_id))}
    clients = {c.id: c for c in db.scalars(select(Client).where(Client.firm_id == firm_id))}
    by_pan: dict[str, list[int]] = {}
    for c in clients.values():
        if pan := client_pan(c):
            by_pan.setdefault(pan, []).append(c.id)
    have = {n.tracker_id: n for n in db.scalars(select(TrackerNotice).where(TrackerNotice.firm_id == firm_id))}
    held: dict[int, dict[int, TrackerNoticeFile]] = {}
    for f in db.scalars(select(TrackerNoticeFile).where(TrackerNoticeFile.firm_id == firm_id)):
        held.setdefault(f.notice_id, {})[f.tracker_id] = f
    matched, want, seen, gone_keys = {}, [], set(), []

    def drop(n: TrackerNotice) -> None:
        for f in held.pop(n.id, {}).values():
            gone_keys.append(f.storage_key)
            db.delete(f)
        db.flush()
        db.delete(n)
        db.flush()

    taken = set(links.values())
    for r in rows:
        cid = links.get(r.id)
        if cid is None:  # by PAN, when it settles it. No link is made: that is what shows the client their status
            same = by_pan.get((r.pan or "").strip().upper(), [])
            cid = same[0] if len(same) == 1 and same[0] not in taken else None
        if cid not in clients:
            continue
        matched[r.id] = {"id": cid, "name": clients[cid].name}
        for x in r.notices:
            if x.id in seen:
                raise HTTPException(409, "A notice is listed twice")
            seen.add(x.id)
            n = have.get(x.id)
            if n and n.client_id != cid:
                drop(n)
                n = None
            if n is None:
                n = TrackerNotice(firm_id=firm_id, client_id=cid, tracker_id=x.id)
                db.add(n)
            for k in ("act", "name", "number", "dated", "due_on", "period", "authority", "amount", "status", "handler"):
                setattr(n, k, getattr(x, k))
            n.area, n.known = area_of(x.act), r.known.model_dump(exclude_none=True)
            db.flush()
            mine, ids = held.get(n.id, {}), {f.id for f in x.files}
            for fid in [i for i in mine if i not in ids]:
                gone_keys.append(mine[fid].storage_key)
                db.delete(mine.pop(fid))
            for f in x.files:
                if f.id in mine:
                    mine[f.id].label = f.label
                elif x.status != "completed":
                    want.append({"notice_id": x.id, "file_id": f.id})
    for tid, n in have.items():
        if tid not in seen:
            drop(n)
    db.flush()
    files.remove(gone_keys)
    return {"matched": matched, "want": want[:FILES_A_ROUND], "more": len(want) > FILES_A_ROUND}


class NoticeFileIn(BaseModel):
    label: str = Field(max_length=60)
    filename: str = Field(max_length=300)
    data: str = Field(max_length=30_000_000)  # base64


def add_file(db: Session, firm_id: int, notice_id: int, file_id: int, x: NoticeFileIn) -> TrackerNoticeFile:
    n = db.scalar(select(TrackerNotice).where(TrackerNotice.firm_id == firm_id, TrackerNotice.tracker_id == notice_id))
    if n is None:
        raise HTTPException(404, "This notice is not here")
    old = db.scalar(select(TrackerNoticeFile).where(TrackerNoticeFile.notice_id == n.id, TrackerNoticeFile.tracker_id == file_id))
    if old:
        return old
    try:
        data = base64.b64decode(x.data, validate=True)
    except (binascii.Error, ValueError) as e:
        raise HTTPException(400, "The file did not arrive whole") from e
    name, data = files.check(x.filename, data)
    f = TrackerNoticeFile(firm_id=firm_id, client_id=n.client_id, notice_id=n.id, tracker_id=file_id, label=x.label, **files.save(firm_id, name, data))
    db.add(f)
    db.flush()
    return f


def draft_of(db: Session, n: TrackerNotice) -> Draft | None:
    return db.scalar(select(Draft).where(Draft.tracker_notice == n.tracker_id, Draft.client_id == n.client_id))


def drafts_for_tracker(db: Session, firm_id: int) -> list[dict]:
    """Each notice's reply: how far it is, and the number of the last approval, so that a copy is taken once after each."""
    q = select(Draft, TrackerNotice.id).join(TrackerNotice, (TrackerNotice.tracker_id == Draft.tracker_notice) & (TrackerNotice.client_id == Draft.client_id)
                                             & (TrackerNotice.firm_id == Draft.firm_id)).where(Draft.firm_id == firm_id)
    return [{"notice_id": d.tracker_notice, "status": d.status, "approval": d.approvals if d.status == "approved" else 0} for d, _ in db.execute(q)]
