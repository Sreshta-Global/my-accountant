"""Messages as the client's people have them: only the groups the firm added them to, for a company their login is for.
They can't make groups, choose who is in one, or write to one of the staff alone."""

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select

from app.core.deps import with_access
from app.models import ChatFile, ChatGroup, ChatMember, ChatMessage, Client
from app.portal import chat, files
from app.portal.auth import PortalCtx, log, portal_ctx

router = APIRouter(prefix="/api/portal", tags=["portal"])


def _open(ctx: PortalCtx, *cols):
    return (select(*cols).select_from(ChatGroup)
            .join(ChatMember, and_(ChatMember.group_id == ChatGroup.id, ChatMember.portal_user_id == ctx.user.id, ChatMember.left_at.is_(None)))
            .where(ChatGroup.firm_id == ctx.user.firm_id, ChatGroup.with_client.is_(True), ChatGroup.client_id.in_(list(ctx.access) or [0])))


def _chat(ctx: PortalCtx, group_id: int) -> tuple[ChatGroup, ChatMember]:
    row = ctx.db.execute(_open(ctx, ChatGroup, ChatMember).where(ChatGroup.id == group_id)).first()
    if row is None:
        raise HTTPException(404, "This conversation is not open to you")
    return row[0], row[1]


def _message(ctx: PortalCtx, me: ChatMember, message_id: int) -> ChatMessage:
    m = ctx.db.get(ChatMessage, message_id)
    if m is None or m.group_id != me.group_id or m.id <= me.after_id or m.note:
        raise HTTPException(404, "Message not found")
    return m


def _people(ctx: PortalCtx, g: ChatGroup, who: dict[int, dict]) -> list[dict]:
    """Everyone who can read this, so the reporting partner too when they haven't joined."""
    c = ctx.db.get(Client, g.client_id)
    ids = {chat.key(m) for m in chat.members(ctx.db, g)} | {c.partner_id or 0}
    now = with_access(ctx.db, c) | {-i for i in chat.clients_people(ctx.db, c.id)}
    return sorted((who[i] for i in ids & now), key=lambda p: (p["client"], p["name"].lower()))


@router.get("/companies/{client_id}/chats")
def chats(client_id: int, ctx: PortalCtx = Depends(portal_ctx)):
    ctx.level(client_id)
    chat.delivered(ctx.db, ChatMember.portal_user_id == ctx.user.id, ChatMember.client_id == client_id)
    rows = ctx.db.execute(_open(ctx, ChatGroup, ChatMember).where(ChatGroup.client_id == client_id)).all()
    who = chat.names(ctx.db, ctx.user.firm_id)
    new = dict(ctx.db.execute(
        _open(ctx, ChatGroup.id, func.count(ChatMessage.id)).join(ChatMessage, ChatMessage.group_id == ChatGroup.id)
        .where(ChatGroup.client_id == client_id, ChatMessage.id > ChatMember.read_id, ChatMessage.id > ChatMember.after_id, ChatMessage.note.is_(False),
               ChatMessage.deleted_at.is_(None), or_(ChatMessage.portal_user_id.is_(None), ChatMessage.portal_user_id != ctx.user.id))
        .group_by(ChatGroup.id)).all())
    tick = chat.ticks(ctx.db, [g for g, _ in rows])
    out = []
    for g, me in rows:
        m = ctx.db.scalar(select(ChatMessage).where(ChatMessage.group_id == g.id, ChatMessage.id > me.after_id, ChatMessage.note.is_(False))
                          .order_by(ChatMessage.id.desc()).limit(1))
        text = (chat.short(m, 100) or ctx.db.scalar(select(ChatFile.filename).where(ChatFile.message_id == m.id).order_by(ChatFile.id).limit(1)) or "") if m else ""
        out.append({"id": g.id, "name": g.name, "people": _people(ctx, g, who), "unread": new.get(g.id, 0),
                    "last": {"by": who[chat.key(m)]["name"], "mine": m.portal_user_id == ctx.user.id, "text": text, "at": m.created_at.isoformat(),
                             "tick": tick(m) if m.portal_user_id == ctx.user.id and not m.deleted_at else None} if m else None,
                    "at": (m.created_at if m else g.created_at).isoformat()})
    return sorted(out, key=lambda x: x["at"], reverse=True)


@router.get("/chats/{group_id}/messages")
def messages(group_id: int, start: int | None = None, ctx: PortalCtx = Depends(portal_ctx)):
    g, me = _chat(ctx, group_id)
    who = chat.names(ctx.db, ctx.user.firm_id)
    return {**chat.page(ctx.db, g, me.after_id, start, -ctx.user.id, who, for_firm=False), "read_id": me.read_id}


@router.post("/chats/{group_id}/messages")
async def send(group_id: int, body: str = Form(""), reply_to: int | None = Form(None), uploads: list[UploadFile] = File([], alias="files"),
               ctx: PortalCtx = Depends(portal_ctx)):
    g, me = _chat(ctx, group_id)
    body = chat.check(body, len(uploads), len(uploads))
    if reply_to is not None:
        _message(ctx, me, reply_to)
    good = await chat.read_all(uploads)
    m = ChatMessage(firm_id=g.firm_id, client_id=g.client_id, group_id=g.id, portal_user_id=ctx.user.id, body=body, reply_to_id=reply_to)
    ctx.db.add(m)
    ctx.db.flush()
    me.read_id = m.id
    kept = [chat.keep(ctx.db, g.firm_id, name, data) for name, data in good]
    chat.attach(ctx.db, m, kept)
    if kept:
        log(ctx.db, ctx.user, "message_files_sent", "chat_group", g.id, client_id=g.client_id, after={"files": [k["filename"] for k in kept]}, ip=ctx.ip)
    return {"id": m.id}


class ReadIn(BaseModel):
    last_id: int


@router.post("/chats/{group_id}/read")
def read(group_id: int, body: ReadIn, ctx: PortalCtx = Depends(portal_ctx)):
    g, me = _chat(ctx, group_id)
    me.read_id = max(me.read_id, min(body.last_id, chat.last_id(ctx.db, g)))
    return {"ok": True}


class BodyIn(BaseModel):
    body: str = Field(max_length=chat.MAX_BODY)


@router.patch("/chats/{group_id}/messages/{message_id}")
def edit(group_id: int, message_id: int, body: BodyIn, ctx: PortalCtx = Depends(portal_ctx)):
    _, me = _chat(ctx, group_id)
    chat.correct(chat.own(_message(ctx, me, message_id), -ctx.user.id), body.body)
    return {"ok": True}


@router.delete("/chats/{group_id}/messages/{message_id}")
def delete(group_id: int, message_id: int, ctx: PortalCtx = Depends(portal_ctx)):
    g, me = _chat(ctx, group_id)
    m = chat.own(_message(ctx, me, message_id), -ctx.user.id)
    chat.hide(m)
    log(ctx.db, ctx.user, "message_deleted", "chat_group", g.id, client_id=g.client_id, after={"message": m.id}, ip=ctx.ip)
    return {"ok": True}


@router.get("/chat-files/{file_id}")
def file(file_id: int, ctx: PortalCtx = Depends(portal_ctx)):
    f = ctx.db.get(ChatFile, file_id)
    if f is None:
        raise HTTPException(404, "File not found")
    g, me = _chat(ctx, f.group_id)
    if _message(ctx, me, f.message_id).deleted_at:
        raise HTTPException(404, "This message was deleted")
    out = files.send(f.filename, f.storage_key)
    log(ctx.db, ctx.user, "file_downloaded", "chat_group", g.id, client_id=g.client_id, after={"filename": f.filename}, ip=ctx.ip)
    return out
