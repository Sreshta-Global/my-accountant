"""What the firm does with the files its clients send: see what is new, open, save as a zip, mark received or ask again,
read into Bills or Sales, and clear from the server what is held elsewhere."""

import os
import re
import tempfile
import zipfile
from pathlib import PurePath

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api import bills, sales
from app.core.audit import audit
from app.core.db import set_tenant
from app.core.deps import Ctx, current_ctx, require, require_any, visible_client_ids
from app.models import ChatFile, ChatGroup, Client, Org, PortalDoc, PortalFolder, PortalRequest, utcnow
from app.portal import files, folders

router = APIRouter(prefix="/api", tags=["portal-files"])
MAX_ZIP = 1024**3
MODULES = {"bills": (bills, bills.SUPPORTED), "sales": (sales, sales.SUPPORTED | sales.WORD)}


@router.get("/portal-inbox")
def inbox(ctx: Ctx = Depends(current_ctx)):
    """Files not marked received yet, over every client this person works on, by folder."""
    q = (select(PortalDoc.client_id, Client.name, PortalDoc.folder_id, PortalDoc.request_id, func.count().label("files"),
                func.sum(PortalDoc.size).label("size"), func.max(PortalDoc.created_at).label("last"))
         .join(Client, Client.id == PortalDoc.client_id)
         .where(PortalDoc.from_client, PortalDoc.status == "sent", Client.firm_id == ctx.firm_id)
         .group_by(PortalDoc.client_id, Client.name, PortalDoc.folder_id, PortalDoc.request_id).order_by(func.max(PortalDoc.created_at).desc()))
    ids = visible_client_ids(ctx)
    if ids is not None:
        q = q.where(PortalDoc.client_id.in_(ids or [0]))
    rows = ctx.db.execute(q).all()
    tree = {f.id: f for f in ctx.db.scalars(select(PortalFolder).where(PortalFolder.client_id.in_({r.client_id for r in rows} or {0})))}
    asked = dict(ctx.db.execute(select(PortalRequest.id, PortalRequest.title).where(PortalRequest.id.in_({r.request_id for r in rows} - {None} or {0}))).all())
    return [{"client_id": r.client_id, "client": r.name, "folder_id": r.folder_id, "path": folders.path_of(tree, r.folder_id),
             "request": asked.get(r.request_id), "files": r.files, "size": r.size, "last_at": r.last.isoformat()} for r in rows]


def _sent(ctx: Ctx, client_id: int, doc_ids: list[int] | None = None, action: str = "prepare") -> list[PortalDoc]:
    """This client's own files: the ones asked for, or all."""
    require_any(ctx, client_id, action)
    q = select(PortalDoc).where(PortalDoc.client_id == client_id, PortalDoc.from_client)
    if doc_ids is not None:
        q = q.where(PortalDoc.id.in_(doc_ids or [0]))
    docs = list(ctx.db.scalars(q.order_by(PortalDoc.filename, PortalDoc.id)))
    if doc_ids is not None and {d.id for d in docs} != set(doc_ids):
        raise HTTPException(404, "File not found. Reload the page.")
    return docs


@router.get("/clients/{client_id}/portal/folders")
def client_folders(client_id: int, ctx: Ctx = Depends(current_ctx)):
    docs = _sent(ctx, client_id, action="view")
    books = folders.in_books(ctx.db, docs)
    can = [d for d in docs if folders.clearable(d, books)]
    return {"folders": folders.tree(ctx.db, client_id), "loose": sum(d.folder_id is None for d in docs),
            "space": {"used": sum(d.size for d in docs if not d.cleared_at), "clearable": sum(d.size for d in can), "clearable_files": len(can), **folders.room()}}


@router.get("/clients/{client_id}/portal/files")
def client_files(client_id: int, folder_id: int | None = None, ctx: Ctx = Depends(current_ctx)):
    """A folder's files with those of the folders below it, each with where it is. Without a folder: files sent before folders existed."""
    docs = _sent(ctx, client_id, action="view")
    rows = folders.all_of(ctx.db, client_id)
    tree = {f.id: f for f in rows}
    if folder_id is None:
        docs = [d for d in docs if d.folder_id is None]
    elif folder_id not in tree:
        raise HTTPException(404, "Folder not found")
    else:
        ids = set(folders.below(rows, folder_id))
        docs = [d for d in docs if d.folder_id in ids]
    books = folders.in_books(ctx.db, docs)
    up = len(folders.path_of(tree, folder_id))
    return [{**folders.file_out(d), "sender": d.sender, "path": folders.path_of(tree, d.folder_id)[up:], "saved": d.saved_at is not None,
             "used_in": d.used_in if d.id in books else None, "used_batch_id": d.used_batch_id,
             "clearable": folders.clearable(d, books)} for d in docs]


@router.get("/clients/{client_id}/portal/folders/{folder_id}/preview")
def preview_files(client_id: int, folder_id: int, level: str = "admin", ctx: Ctx = Depends(current_ctx)):
    """A folder as the client sees it (View as client)."""
    require_any(ctx, client_id, "view")
    f = ctx.db.get(PortalFolder, folder_id)
    if f is None or f.client_id != client_id or (level != "admin" and f.admin_only):
        raise HTTPException(404, "Folder not found")
    return [{**folders.file_out(d), "mine": False} for d in folders.files_in(ctx.db, [f.id])]


class DocsIn(BaseModel):
    doc_ids: list[int] = Field(min_length=1, max_length=5000)


@router.post("/clients/{client_id}/portal/receive")
def receive(client_id: int, body: DocsIn, ctx: Ctx = Depends(current_ctx)):
    docs = _sent(ctx, client_id, body.doc_ids)
    for d in docs:
        d.status, d.reply = "received", None
    audit(ctx.db, ctx.user, "portal_doc.received", "client", client_id, client_id=client_id, after={"files": [d.filename for d in docs]})
    return {"ok": True}


class AgainIn(BaseModel):
    reply: str = Field(min_length=1, max_length=300)


@router.post("/portal-docs/{doc_id}/again")
def ask_again(doc_id: int, body: AgainIn, ctx: Ctx = Depends(current_ctx)):
    """One file is wanted again, with why. Its request, if any, is open again."""
    d = ctx.db.get(PortalDoc, doc_id)
    if d is None or not d.from_client:
        raise HTTPException(404, "File not found")
    require_any(ctx, d.client_id, "prepare")
    if d.cleared_at:
        raise HTTPException(409, "This file was received and cleared")
    if d.folder_id is None:
        raise HTTPException(400, "Ask again on the request itself")
    if not body.reply.strip():
        raise HTTPException(400, "Say what is wrong with it")
    d.status, d.reply = "again", body.reply.strip()
    r = ctx.db.get(PortalRequest, d.request_id) if d.request_id else None
    if r:
        r.status, r.reply, r.accepted_at = "open", f"{d.filename}: {d.reply}", None
    audit(ctx.db, ctx.user, "portal_doc.again", "portal_doc", d.id, client_id=d.client_id, after={"filename": d.filename, "reply": d.reply})
    return {"ok": True}


# ---- a copy at the firm ---------------------------------------------------------------------------------------------
def _safe(part: str) -> str:
    """One name inside the zip that Windows can also write, and that can't climb out of the folder."""
    return re.sub(r'[\x00-\x1f\\/:*?"<>|]', "_", part).strip(" .") or "file"


@router.post("/clients/{client_id}/portal/zip")
def as_zip(client_id: int, body: DocsIn, background: BackgroundTasks, ctx: Ctx = Depends(current_ctx)):
    """The files in their folders, as one zip. Saying that it was saved is a separate call, made once it is on the person's disk."""
    docs = [d for d in _sent(ctx, client_id, body.doc_ids, "view") if not d.cleared_at]
    size = sum(d.size for d in docs)
    if not docs:
        raise HTTPException(400, "These files were already cleared from the server")
    if size > MAX_ZIP:
        raise HTTPException(400, "This is more than 1 GB. Open a smaller folder and save it from there.")
    if folders.room()["free"] < size + folders.KEEP_FREE:
        raise HTTPException(507, "The server's storage is nearly full. Save a smaller folder first and clear it.")
    tree = {f.id: f for f in folders.all_of(ctx.db, client_id)}
    fd, tmp = tempfile.mkstemp(suffix=".zip")
    background.add_task(os.unlink, tmp)
    used: set[str] = set()
    try:
        with os.fdopen(fd, "wb") as out, zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:  # photos and PDFs don't get smaller
            for d in docs:
                p = PurePath(_safe(d.filename))
                where = "/".join(_safe(x) for x in folders.path_of(tree, d.folder_id))
                name, n = f"{where}/{p.name}".lstrip("/"), 2
                while name.lower() in used:
                    name, n = f"{where}/{p.stem} ({n}){p.suffix}".lstrip("/"), n + 1
                used.add(name.lower())
                z.writestr(name, files.load(d.storage_key))
    except BaseException:
        os.unlink(tmp)
        raise
    audit(ctx.db, ctx.user, "portal_doc.zip", "client", client_id, client_id=client_id, after={"files": [d.filename for d in docs], "size": size})
    return FileResponse(tmp, media_type="application/zip", filename="files.zip", headers={"Cache-Control": "no-store"}, background=background)


@router.post("/clients/{client_id}/portal/saved")
def saved(client_id: int, body: DocsIn, ctx: Ctx = Depends(current_ctx)):
    docs = [d for d in _sent(ctx, client_id, body.doc_ids) if not d.cleared_at]
    for d in docs:
        d.saved_at = utcnow()
    audit(ctx.db, ctx.user, "portal_doc.saved", "client", client_id, client_id=client_id, after={"files": [d.filename for d in docs]})
    return {"ok": True}


# ---- into Bills or Sales --------------------------------------------------------------------------------------------
class PushIn(DocsIn):
    to: str
    org_id: int
    name: str = Field("", max_length=200)


@router.post("/clients/{client_id}/portal/push")
def push(client_id: int, body: PushIn, ctx: Ctx = Depends(current_ctx)):
    """The files as one batch in Bills or Sales. They are marked received. A file goes in once, unless it was deleted there."""
    if body.to not in MODULES:
        raise HTTPException(400, "Choose Bills or Sales")
    module, kinds = MODULES[body.to]
    require(ctx, client_id, body.to, "prepare")
    org = ctx.db.get(Org, body.org_id)
    if not org or org.client_id != client_id:
        raise HTTPException(400, "Org does not belong to this client")
    docs = _sent(ctx, client_id, body.doc_ids)
    books = folders.in_books(ctx.db, docs)
    go, left = [], []
    for d in docs:
        why = ("cleared from the server" if d.cleared_at else "wanted again" if d.status == "again"
               else "already sent" if d.id in books
               else "this kind of file can't be read there" if PurePath(d.filename).suffix.lower() not in kinds else None)
        left.append({"filename": d.filename, "why": why}) if why else go.append(d)
    if not go:
        raise HTTPException(400, "None of these can be sent: " + "; ".join(sorted({f"{x['filename']} ({x['why']})" for x in left})[:5]))
    if len(go) > module.MAX_FILES:
        raise HTTPException(400, f"At most {module.MAX_FILES} files in one batch. Send a smaller folder.")
    ids = [d.id for d in go]
    batch = module.start_batch(ctx, client_id, org, body.name, ((d.filename, files.load(d.storage_key)) for d in go), [])
    set_tenant(ctx.db, ctx.user.firm_id, ctx.is_platform_admin)  # the batch was committed
    for d in ctx.db.scalars(select(PortalDoc).where(PortalDoc.id.in_(ids))):
        d.status, d.reply, d.used_in, d.used_batch_id = "received", None, body.to, batch["id"]
    audit(ctx.db, ctx.user, "portal_doc.push", "client", client_id, client_id=client_id, org_id=org.id,
          after={"to": body.to, "batch": batch["id"], "files": len(go), "left_out": left})
    return {"batch_id": batch["id"], "name": batch["name"], "sent": len(go), "left_out": left}


# ---- clearing -------------------------------------------------------------------------------------------------------
class ClearIn(BaseModel):
    doc_ids: list[int] | None = Field(None, max_length=5000)  # empty: everything of this client that can be cleared


@router.post("/clients/{client_id}/portal/clear")
def clear(client_id: int, body: ClearIn, ctx: Ctx = Depends(current_ctx)):
    """Takes the files off the server for good. Only those received and held elsewhere; the record of each stays."""
    docs = _sent(ctx, client_id, body.doc_ids)
    books = folders.in_books(ctx.db, docs)
    can = [d for d in docs if folders.clearable(d, books)]
    for d in can:
        d.cleared_at = utcnow()
    audit(ctx.db, ctx.user, "portal_doc.clear", "client", client_id, client_id=client_id,
          after={"files": [{"id": d.id, "filename": d.filename, "sha256": d.sha256} for d in can]})
    keys, freed = [d.storage_key for d in can], sum(d.size for d in can)
    # the same files in the client's WhatsApp conversation share their room, and go with them
    keys += ctx.db.scalars(select(ChatFile.storage_key).join(ChatGroup, ChatGroup.id == ChatFile.group_id).where(
        ChatFile.client_id == client_id, ChatGroup.wa_phone.isnot(None), ChatFile.sha256.in_([d.sha256 for d in can])))
    ctx.db.commit()  # the files go only once this is saved
    files.remove(keys)
    return {"cleared": len(can), "freed": freed, "kept": len([d for d in docs if not d.cleared_at])}
