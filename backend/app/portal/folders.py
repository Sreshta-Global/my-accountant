"""The client's folders and the files in them: shared by the client's own routes and the firm's."""

import re
import shutil
from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.storage import storage
from app.models import Bill, Client, ComplianceItem, PortalDoc, PortalFolder, PortalRequest, SalesInvoice
from app.portal import files

MAX_FOLDERS, MAX_DEPTH = 2000, 8  # of one client
MAX_FILES = 1000  # in one folder
KEEP_FREE = 3 * 1024**3  # the database is on the same disk


def clean_name(v: str) -> str:
    """A name that is also safe as a folder on Windows, as it becomes one in the zip."""
    v = re.sub(r'[\x00-\x1f\x7f\\/:*?"<>|]+', " ", v)
    v = re.sub(r"\s+", " ", v).strip(" .")[:120].strip(" .")
    if not v:
        raise HTTPException(400, "Give the folder a name")
    return v


def month_name(period: str) -> str:
    return date(int(period[:4]), int(period[5:]), 1).strftime("%B %Y")


def all_of(db: Session, client_id: int, level: str = "admin") -> list[PortalFolder]:
    q = select(PortalFolder).where(PortalFolder.client_id == client_id)
    if level != "admin":
        q = q.where(PortalFolder.admin_only.is_(False))
    return list(db.scalars(q.order_by(PortalFolder.id)))


def below(rows: list[PortalFolder], folder_id: int) -> list[int]:
    """The folder and every folder under it."""
    kids: dict[int | None, list[int]] = {}
    for f in rows:
        kids.setdefault(f.parent_id, []).append(f.id)
    out = [folder_id]
    for i in out:
        out += kids.get(i, [])
    return out


def path_of(rows: dict[int, PortalFolder], folder_id: int | None) -> list[str]:
    out: list[str] = []
    while folder_id is not None and folder_id in rows:
        out.insert(0, rows[folder_id].name)
        folder_id = rows[folder_id].parent_id
    return out


def get_or_make(db: Session, c: Client, parent: PortalFolder | None, name: str, *, level: str = "admin", private: bool = False,
                **made_by) -> PortalFolder:
    """The folder of that name, made if it isn't there. Picking a name that exists opens that folder."""
    name = clean_name(name)
    rows = all_of(db, c.id, level)
    pid = parent.id if parent else None
    for f in rows:
        if f.parent_id == pid and f.name.lower() == name.lower() and (parent or f.admin_only == private or not private):
            return f
    if len(rows) >= MAX_FOLDERS:
        raise HTTPException(400, "There are too many folders. Please ask your accountant.")
    if parent and len(path_of({f.id: f for f in rows}, parent.id)) >= MAX_DEPTH:
        raise HTTPException(400, f"Folders can go {MAX_DEPTH} deep at most")
    f = PortalFolder(firm_id=c.firm_id, client_id=c.id, parent_id=pid, name=name, admin_only=private or bool(parent and parent.admin_only), **made_by)
    db.add(f)
    db.flush()
    return f


def _tracker_month(db: Session, r: PortalRequest) -> str | None:
    """What the work tracker's task is for, such as November 2026 or Q2 2026-27."""
    label = db.scalar(select(ComplianceItem.period).where(ComplianceItem.request_id == r.id).limit(1))
    for pattern in ("%B %Y", "%b %Y", "%b-%Y", "%b %y", "%b-%y"):
        try:
            return month_name(datetime.strptime(label or "", pattern).strftime("%Y-%m"))
        except ValueError:
            pass
    return label or None


def for_request(db: Session, c: Client, r: PortalRequest) -> PortalFolder:
    """The request's own folder, inside its month's when it has one."""
    f = db.scalar(select(PortalFolder).where(PortalFolder.request_id == r.id).limit(1))
    if f:
        return f
    everyone = [x for x in all_of(db, c.id) if not x.admin_only]
    parent = None
    month = month_name(r.period) if r.period else _tracker_month(db, r)
    if month:
        name = clean_name(month)
        parent = next((x for x in everyone if x.parent_id is None and x.name.lower() == name.lower()), None)
        if parent is None:
            parent = PortalFolder(firm_id=c.firm_id, client_id=c.id, name=name, created_by=r.created_by)
            db.add(parent)
            db.flush()
    pid, name = parent.id if parent else None, clean_name(r.title)
    same = [x for x in everyone if x.parent_id == pid and x.name.lower() == name.lower()]
    f = next((x for x in same if x.request_id is None), None)
    if f is None or r.admin_only:  # one they had already made is used as it is
        name += f" ({len(same) + 1})" if same else ""
        f = PortalFolder(firm_id=c.firm_id, client_id=c.id, parent_id=pid, name=name, admin_only=r.admin_only, created_by=r.created_by)
        db.add(f)
    f.request_id = r.id
    db.flush()
    return f


def forget_request(db: Session, r: PortalRequest) -> None:
    """A request that is going away leaves its folder only if there is something in it."""
    f = db.scalar(select(PortalFolder).where(PortalFolder.request_id == r.id).limit(1))
    if f is None:
        return
    f.request_id = None
    db.flush()
    if is_empty(db, f):
        parent = db.get(PortalFolder, f.parent_id) if f.parent_id else None
        db.delete(f)
        db.flush()
        if parent and parent.created_by_portal is None and parent.request_id is None and is_empty(db, parent):
            db.delete(parent)
            db.flush()


def is_empty(db: Session, f: PortalFolder) -> bool:
    return (db.scalar(select(PortalFolder.id).where(PortalFolder.parent_id == f.id).limit(1)) is None
            and db.scalar(select(PortalDoc.id).where(PortalDoc.folder_id == f.id).limit(1)) is None)


def rename(db: Session, f: PortalFolder, name: str, rows: list[PortalFolder]) -> None:
    name = clean_name(name)
    if any(x.id != f.id and x.parent_id == f.parent_id and x.name.lower() == name.lower() for x in rows):
        raise HTTPException(409, f'There is already a folder named "{name}" here')
    f.name = name


def set_private(db: Session, f: PortalFolder, private: bool, *, by_firm: bool = False) -> None:
    """For the client admin only, or for everyone at the client; with everything below."""
    rows = all_of(db, f.client_id)
    ids = below(rows, f.id)
    if not by_firm and any(x.id in ids and x.request_id for x in rows):
        raise HTTPException(409, "Your accountant asked for documents in this folder. Ask them to change who sees it.")
    if not private and f.parent_id and db.get(PortalFolder, f.parent_id).admin_only:
        raise HTTPException(409, "This is inside a private folder")
    for x in rows:
        if x.id in ids:
            x.admin_only = private
    for d in db.scalars(select(PortalDoc).where(PortalDoc.folder_id.in_(ids))):
        d.admin_only = private


def tree(db: Session, client_id: int, level: str = "admin") -> list[dict]:
    """Every folder with what is directly in it. The screens add up the folders below."""
    n = {r.folder_id: r for r in db.execute(
        select(PortalDoc.folder_id, func.count().label("files"), func.count().filter(PortalDoc.status == "again").label("again"),
               func.count().filter(PortalDoc.status == "sent").label("sent"), func.max(PortalDoc.created_at).label("last"))
        .where(PortalDoc.client_id == client_id, PortalDoc.folder_id.isnot(None)).group_by(PortalDoc.folder_id))}
    out = []
    for f in all_of(db, client_id, level):
        c = n.get(f.id)
        out.append({"id": f.id, "parent_id": f.parent_id, "name": f.name, "admin_only": f.admin_only, "request_id": f.request_id,
                    "files": c.files if c else 0, "again": c.again if c else 0, "sent": c.sent if c else 0,
                    "last_at": c.last.isoformat() if c else None})
    return out


def file_out(d: PortalDoc) -> dict:
    """What the client may know of a file. That a copy was saved or read into the books is the firm's own matter."""
    return {"id": d.id, "folder_id": d.folder_id, "filename": d.filename, "size": d.size, "status": d.status, "reply": d.reply,
            "cleared": d.cleared_at is not None, "by": d.uploaded_by_portal, "via": d.via, "created_at": d.created_at.isoformat()}


def files_in(db: Session, folder_ids: list[int]) -> list[PortalDoc]:
    return list(db.scalars(select(PortalDoc).where(PortalDoc.folder_id.in_(folder_ids or [0])).order_by(PortalDoc.filename, PortalDoc.id)))


def room() -> dict:
    root = storage.root
    root.mkdir(parents=True, exist_ok=True)
    u = shutil.disk_usage(root)
    return {"free": u.free, "total": u.total}


def full() -> bool:
    return room()["free"] < KEEP_FREE


async def receive(db: Session, f: PortalFolder, uploads: list, user_id: int, note) -> dict:
    """What the client uploads into a folder. All are checked before any is kept."""
    if full():
        raise HTTPException(507, "We can't take more files just now. Please tell your accountant that the storage is full.")
    return put(db, f, [await files.read(u) for u in uploads], note, uploaded_by_portal=user_id)


def put(db: Session, f: PortalFolder, good: list[tuple[str, bytes]], note, **who) -> dict:
    """Checked files into a folder. The same file twice in a folder is kept once."""
    have = db.execute(select(PortalDoc.sha256, PortalDoc.status).where(PortalDoc.folder_id == f.id)).all()
    if len(have) + len(good) > MAX_FILES:
        raise HTTPException(400, f"A folder holds at most {MAX_FILES} files. Make another folder for the rest.")
    r = db.get(PortalRequest, f.request_id) if f.request_id else None
    asked = r if r and r.status != "accepted" else None  # what comes after a request is complete is just a file in the folder
    seen = {h for h, st in have if st != "again"}
    same, added = 0, 0
    for name, data in good:
        kept = files.save(f.firm_id, name, data)
        if kept["sha256"] in seen:
            files.remove([kept["storage_key"]])
            same += 1
            continue
        seen.add(kept["sha256"])
        d = PortalDoc(firm_id=f.firm_id, client_id=f.client_id, folder_id=f.id, request_id=asked.id if asked else None, title=name[:200],
                      admin_only=f.admin_only, **who, **kept)
        db.add(d)
        db.flush()
        added += 1
        note(d, asked)
    if asked and added:
        asked.status, asked.reply = "received", None
    return {"ok": True, "added": added, "same": same}


def in_books(db: Session, docs: list[PortalDoc]) -> set[int]:
    """The files whose copy is still in Bills or Sales. Deleting a bill or its batch there deletes that copy."""
    out: set[int] = set()
    for kind, m in (("bills", Bill), ("sales", SalesInvoice)):
        mine = [d for d in docs if d.used_in == kind]
        if mine:
            there = set(db.execute(select(m.batch_id, m.file_sha256).where(m.batch_id.in_({d.used_batch_id for d in mine}), m.upload_id.isnot(None))).all())
            out |= {d.id for d in mine if (d.used_batch_id, d.sha256) in there}
    return out


def clearable(d: PortalDoc, books: set[int]) -> bool:
    """Only what the firm has marked received and holds elsewhere."""
    return d.status == "received" and d.cleared_at is None and (d.saved_at is not None or d.id in books)
