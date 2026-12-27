"""Messages among the firm's staff: one to one, staff groups, and groups about one client. Clients are never in these.

Who sees a conversation: its members, and for a client's groups also that client's reporting partner. Either way a
client's group opens only for staff who have access to the client. A firm admin gets no more than anyone else."""

from datetime import datetime, timedelta
from pathlib import PurePath

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select

from app.api.portal_files import MODULES
from app.core.audit import audit
from app.core.db import set_tenant
from app.core.deps import Ctx, current_ctx, require, require_any, visible_client_ids, with_access
from app.core.storage import storage
from app.models import ChatFile, ChatGroup, ChatMember, ChatMessage, Client, Org, PortalDoc, User, utcnow
from app.portal import files, folders, view

router = APIRouter(prefix="/api/messages", tags=["messages"])
PAGE, WINDOW = 50, 300
MAX_BODY, MAX_FILES, MAX_PEOPLE = 8000, 10, 100
EDIT_FOR = timedelta(minutes=15)


def _staff(ctx: Ctx = Depends(current_ctx)) -> Ctx:
    if ctx.firm_id is None:
        raise HTTPException(400, "Platform admins act inside a firm; sign in as a firm user")
    return ctx


def _open_to(ctx: Ctx, *cols):
    """Rows of the conversations this person may open, with their membership (none for the reporting partner)."""
    q = (select(*cols, ChatGroup, ChatMember, Client).select_from(ChatGroup)
         .outerjoin(ChatMember, and_(ChatMember.group_id == ChatGroup.id, ChatMember.user_id == ctx.user.id, ChatMember.left_at.is_(None)))
         .outerjoin(Client, Client.id == ChatGroup.client_id)
         .where(ChatGroup.firm_id == ctx.firm_id, or_(ChatMember.id.isnot(None), Client.partner_id == ctx.user.id)))
    ids = visible_client_ids(ctx)
    return q if ids is None else q.where(or_(ChatGroup.client_id.is_(None), ChatGroup.client_id.in_(ids or [0])))


# A partner sees everything in a client's group; a member, what came after they joined.
_SEEN = or_(Client.partner_id == ChatMember.user_id, ChatMember.id.is_(None), ChatMessage.id > ChatMember.after_id)


class Chat:
    """One conversation as this person has it."""

    def __init__(self, ctx: Ctx, group_id: int, *, member: bool = False):
        row = ctx.db.execute(_open_to(ctx).where(ChatGroup.id == group_id)).first()
        if row is None:
            raise HTTPException(404, "This conversation is not open to you")
        self.ctx, (self.g, self.me, self.client) = ctx, row
        self.partner = bool(self.client and self.client.partner_id == ctx.user.id)
        if member and self.me is None:
            raise HTTPException(403, "Join this group to write in it")
        self.after = 0 if self.partner else self.me.after_id

    def members(self) -> list[tuple[ChatMember, User]]:
        return [tuple(r) for r in self.ctx.db.execute(
            select(ChatMember, User).join(User, User.id == ChatMember.user_id)
            .where(ChatMember.group_id == self.g.id, ChatMember.left_at.is_(None)).order_by(User.name)).all()]

    def manages(self) -> bool:
        """The maker, the reporting partner, or a firm admin in the group. Anyone in it, once the maker has left."""
        if self.g.direct_key:
            return False
        if self.partner or (self.me and (self.ctx.user.role == "firm_admin" or self.g.created_by == self.ctx.user.id)):
            return True
        return self.me is not None and self.g.created_by not in {u.id for _, u in self.members() if u.is_active}

    def message(self, message_id: int) -> ChatMessage:
        m = self.ctx.db.get(ChatMessage, message_id)
        if m is None or m.group_id != self.g.id or m.id <= self.after or m.note:
            raise HTTPException(404, "Message not found")
        return m

    def write(self, body: str, **kw) -> ChatMessage:
        m = ChatMessage(firm_id=self.g.firm_id, client_id=self.g.client_id, group_id=self.g.id, user_id=self.ctx.user.id, body=body, **kw)
        self.ctx.db.add(m)
        self.ctx.db.flush()
        if self.me:
            self.me.read_id = m.id
        return m

    def last_id(self) -> int:
        return self.ctx.db.scalar(select(func.max(ChatMessage.id)).where(ChatMessage.group_id == self.g.id)) or 0

    def log(self, action: str, **after) -> None:
        """What was done, never what was said."""
        audit(self.ctx.db, self.ctx.user, f"messages.{action}", "chat_group", self.g.id, client_id=self.g.client_id, after=after or None)


def _people(ctx: Ctx) -> dict[int, User]:
    return {u.id: u for u in ctx.db.scalars(select(User).where(User.firm_id == ctx.firm_id))}


def _person(u: User) -> dict:
    return {"id": u.id, "name": u.name, "designation": u.designation}


def _file(f: ChatFile) -> dict:
    return {"id": f.id, "filename": f.filename, "size": f.size, "saved_to": f.saved_to or []}


def _short(m: ChatMessage, n: int = 160) -> str:
    return "Deleted message" if m.deleted_at else " ".join(m.body.split())[:n]


# ---- the list -----------------------------------------------------------------------------------------------------
def _unread(ctx: Ctx):
    """Unread messages for each conversation this person is in."""
    q = _open_to(ctx, func.count(ChatMessage.id).label("n")).join(ChatMessage, ChatMessage.group_id == ChatGroup.id).where(
        ChatMember.id.isnot(None), ChatMessage.id > ChatMember.read_id, ChatMessage.id > ChatMember.after_id,
        ChatMessage.user_id != ctx.user.id, ChatMessage.note.is_(False), ChatMessage.deleted_at.is_(None))
    return q.with_only_columns(ChatGroup.id, func.count(ChatMessage.id)).group_by(ChatGroup.id)


@router.get("/unread")
def unread(ctx: Ctx = Depends(_staff)):
    return {"count": sum(n for _, n in ctx.db.execute(_unread(ctx)).all())}


@router.get("/people")
def people(client_id: int | None = None, ctx: Ctx = Depends(_staff)):
    """The staff one can write to; for a client's group, those with access to the client."""
    us = [u for u in _people(ctx).values() if u.is_active]
    if client_id is not None:
        require_any(ctx, client_id, "view")
        c = ctx.db.get(Client, client_id)
        may = with_access(ctx.db, c)
        us = [u for u in us if u.id in may]
        return [{**_person(u), "partner": u.id == c.partner_id} for u in sorted(us, key=lambda u: u.name.lower())]
    return [{**_person(u), "partner": False} for u in sorted(us, key=lambda u: u.name.lower())]


@router.get("/chats")
def chats(ctx: Ctx = Depends(_staff)):
    rows = [(g, m, c) for g, m, c in ctx.db.execute(_open_to(ctx)).all()]
    ids = [g.id for g, _, _ in rows] or [0]
    new = dict(ctx.db.execute(_unread(ctx)).all())
    newest = select(func.max(ChatMessage.id)).where(ChatMessage.group_id.in_(ids), ChatMessage.note.is_(False)).group_by(ChatMessage.group_id)
    last = {m.group_id: m for m in ctx.db.scalars(select(ChatMessage).where(ChatMessage.id.in_(newest)))}
    with_file = dict(ctx.db.execute(select(ChatFile.message_id, func.min(ChatFile.filename)).where(ChatFile.message_id.in_([m.id for m in last.values()] or [0]))
                                    .group_by(ChatFile.message_id)).all())
    who = _people(ctx)
    out = []
    for g, me, c in rows:
        partner = bool(c and c.partner_id == ctx.user.id)
        m = last.get(g.id)
        if m and not partner and m.id <= me.after_id:
            m = None
        other = None
        if g.direct_key:
            other = who.get(next(int(i) for i in g.direct_key.split("-") if int(i) != ctx.user.id))
        out.append({"id": g.id, "kind": "direct" if g.direct_key else "client" if g.client_id else "staff",
                    "name": other.name if other else g.name, "designation": other.designation if other else None,
                    "client_id": g.client_id, "client": c.name if c else None, "joined": me is not None, "unread": new.get(g.id, 0),
                    "last": {"by": who[m.user_id].name, "mine": m.user_id == ctx.user.id, "text": _short(m, 100) or with_file.get(m.id, ""),
                             "at": m.created_at.isoformat()} if m else None,
                    "at": (m.created_at if m else g.created_at).isoformat()})
    return sorted(out, key=lambda x: x["at"], reverse=True)


# ---- making and changing groups -------------------------------------------------------------------------------------
class ChatIn(BaseModel):
    user_ids: list[int] = Field(min_length=1, max_length=MAX_PEOPLE)
    direct: bool = False
    name: str = Field("", max_length=80)
    client_id: int | None = None


def _choose(ctx: Ctx, ids: list[int], client: Client | None) -> list[User]:
    all_ = _people(ctx)
    us = [all_[i] for i in dict.fromkeys(ids) if i in all_ and all_[i].is_active and i != ctx.user.id]
    if len(us) != len(set(ids) - {ctx.user.id}):
        raise HTTPException(404, "One of these people is not in your firm any more. Reload the page.")
    if client:
        may = with_access(ctx.db, client)
        no = [u.name for u in us if u.id not in may]
        if no:
            raise HTTPException(400, f"{', '.join(no)} can't be added: no access to {client.name}")
    return us


@router.post("/chats")
def create(body: ChatIn, ctx: Ctx = Depends(_staff)):
    client = None
    if body.client_id is not None:
        require_any(ctx, body.client_id, "view")
        client = ctx.db.get(Client, body.client_id)
    us = _choose(ctx, body.user_ids, client)
    if not us:
        raise HTTPException(400, "Choose at least one other person")
    if body.direct:
        if len(us) != 1 or client:
            raise HTTPException(400, "A one-to-one conversation is with one person")
        a, b = sorted((ctx.user.id, us[0].id))
        key = f"{a}-{b}"
        ctx.db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"chat:{key}"))))  # both may start it at the same moment
        g = ctx.db.scalar(select(ChatGroup).where(ChatGroup.firm_id == ctx.firm_id, ChatGroup.direct_key == key))
        if g:
            return {"id": g.id}
        g = ChatGroup(firm_id=ctx.firm_id, direct_key=key, created_by=ctx.user.id)
    else:
        name = " ".join(body.name.split())
        if not name:
            raise HTTPException(400, "Give the group a name")
        g = ChatGroup(firm_id=ctx.firm_id, client_id=client.id if client else None, name=name, created_by=ctx.user.id)
    ctx.db.add(g)
    ctx.db.flush()
    for i in [ctx.user.id, *(u.id for u in us)]:
        ctx.db.add(ChatMember(firm_id=g.firm_id, client_id=g.client_id, group_id=g.id, user_id=i))
    ctx.db.flush()
    if not body.direct:
        ch = Chat(ctx, g.id)
        ch.write(f"{ctx.user.name} made this group with {', '.join(u.name for u in us)}", note=True)
        ch.log("group_create", name=g.name, people=[ctx.user.id, *(u.id for u in us)])
    return {"id": g.id}


@router.get("/chats/{group_id}")
def detail(group_id: int, ctx: Ctx = Depends(_staff)):
    ch = Chat(ctx, group_id)
    g, c = ch.g, ch.client
    seen = (ChatMessage.group_id == g.id, ChatMessage.id > ch.after, ChatMessage.deleted_at.is_(None))
    who = _people(ctx)
    pins = ctx.db.scalars(select(ChatMessage).where(*seen, ChatMessage.pinned_at.isnot(None)).order_by(ChatMessage.pinned_at.desc()).limit(20))
    fs = ctx.db.execute(select(ChatFile, ChatMessage).join(ChatMessage, ChatMessage.id == ChatFile.message_id).where(*seen)
                        .order_by(ChatFile.id.desc()).limit(200)).all()
    members = ch.members()
    may = with_access(ctx.db, c) if c else None
    other = next((u for _, u in members if u.id != ctx.user.id), None) if g.direct_key else None
    return {"id": g.id, "kind": "direct" if g.direct_key else "client" if c else "staff", "name": other.name if other else g.name,
            "client_id": g.client_id, "client": c.name if c else None, "joined": ch.me is not None, "manages": ch.manages(),
            "members": [{**_person(u), "partner": bool(c and c.partner_id == u.id), "read_id": m.read_id,
                         "off": not u.is_active or bool(may is not None and u.id not in may)} for m, u in members],
            "pins": [{"id": m.id, "text": _short(m) or "File", "by": who[m.user_id].name, "at": m.created_at.isoformat()} for m in pins],
            "files": [{**_file(f), "message_id": m.id, "by": who[m.user_id].name, "at": m.created_at.isoformat()} for f, m in fs]}


class NameIn(BaseModel):
    name: str = Field(max_length=80)


def _managed(ctx: Ctx, group_id: int) -> Chat:
    ch = Chat(ctx, group_id)
    if not ch.manages():
        raise HTTPException(403, "Only the person who made this group, the reporting partner or a firm admin in it can do this")
    return ch


@router.patch("/chats/{group_id}")
def rename(group_id: int, body: NameIn, ctx: Ctx = Depends(_staff)):
    ch = _managed(ctx, group_id)
    name = " ".join(body.name.split())
    if not name:
        raise HTTPException(400, "Give the group a name")
    if name != ch.g.name:
        ch.log("group_rename", before=ch.g.name, name=name)
        ch.g.name = name
        ch.write(f"{ctx.user.name} named this group {name}", note=True)
    return {"ok": True}


def _let_in(ch: Chat, u: User, after: int) -> bool:
    m = ch.ctx.db.scalar(select(ChatMember).where(ChatMember.group_id == ch.g.id, ChatMember.user_id == u.id))
    if m and m.left_at is None:
        return False
    if m is None:
        m = ChatMember(firm_id=ch.g.firm_id, client_id=ch.g.client_id, group_id=ch.g.id, user_id=u.id)
        ch.ctx.db.add(m)
    m.left_at, m.after_id, m.read_id = None, after, max(after, m.read_id or 0)
    ch.ctx.db.flush()
    return True


class AddIn(BaseModel):
    user_ids: list[int] = Field(min_length=1, max_length=MAX_PEOPLE)
    show_old: bool = False  # otherwise they see what comes from now on


@router.post("/chats/{group_id}/members")
def add(group_id: int, body: AddIn, ctx: Ctx = Depends(_staff)):
    ch = _managed(ctx, group_id)
    us = _choose(ctx, body.user_ids, ch.client)
    if len(ch.members()) + len(us) > MAX_PEOPLE:
        raise HTTPException(400, f"A group holds at most {MAX_PEOPLE} people")
    after = 0 if body.show_old else ch.last_id()
    new = [u for u in us if _let_in(ch, u, after)]
    if new:
        ch.write(f"{ctx.user.name} added {', '.join(u.name for u in new)}", note=True)
        ch.log("member_add", people=[u.id for u in new], show_old=body.show_old)
    return {"added": len(new)}


@router.post("/chats/{group_id}/join")
def join(group_id: int, ctx: Ctx = Depends(_staff)):
    """The reporting partner going into one of their client's groups."""
    ch = Chat(ctx, group_id)
    if ch.me is None:
        _let_in(ch, ctx.user, 0)
        ch = Chat(ctx, group_id)
        ch.me.read_id = ch.last_id()
        ch.write(f"{ctx.user.name} joined as the reporting partner", note=True)
        ch.log("member_join")
    return {"ok": True}


@router.delete("/chats/{group_id}/members/{user_id}")
def remove(group_id: int, user_id: int, ctx: Ctx = Depends(_staff)):
    leaving = user_id == ctx.user.id
    ch = Chat(ctx, group_id, member=True) if leaving else _managed(ctx, group_id)
    if ch.g.direct_key:
        raise HTTPException(400, "A one-to-one conversation has no members to change")
    row = next(((m, u) for m, u in ch.members() if u.id == user_id), None)
    if row is None:
        raise HTTPException(404, "This person is not in the group")
    m, u = row
    ch.write(f"{ctx.user.name} left" if leaving else f"{ctx.user.name} removed {u.name}", note=True)
    m.left_at = utcnow()
    ch.log("member_leave" if leaving else "member_remove", person=u.id)
    return {"ok": True}


# ---- messages -------------------------------------------------------------------------------------------------------
@router.get("/chats/{group_id}/messages")
def messages(group_id: int, start: int | None = None, ctx: Ctx = Depends(_staff)):
    """The latest ones, or those from `start` on. `older` is where to start for one more page above."""
    ch = Chat(ctx, group_id)
    base = select(ChatMessage).where(ChatMessage.group_id == ch.g.id, ChatMessage.id > ch.after)
    if start is None:
        ms = list(ctx.db.scalars(base.order_by(ChatMessage.id.desc()).limit(PAGE)))[::-1]
        more = False
    else:
        ms = list(ctx.db.scalars(base.where(ChatMessage.id >= start).order_by(ChatMessage.id).limit(WINDOW + 1)))
        more, ms = len(ms) > WINDOW, ms[:WINDOW]
    above = list(ctx.db.scalars(base.with_only_columns(ChatMessage.id).where(ChatMessage.id < ms[0].id).order_by(ChatMessage.id.desc()).limit(PAGE))) if ms else []
    who, ids = _people(ctx), [m.id for m in ms] or [0]
    fs: dict[int, list[ChatFile]] = {}
    for f in ctx.db.scalars(select(ChatFile).where(ChatFile.message_id.in_(ids)).order_by(ChatFile.id)):
        fs.setdefault(f.message_id, []).append(f)
    quoted = {m.id: m for m in ctx.db.scalars(select(ChatMessage).where(ChatMessage.id.in_({m.reply_to_id for m in ms} - {None} or {0}), ChatMessage.id > ch.after))}
    keeps = ch.partner or ctx.user.role == "firm_admin"  # may read what a message said before it was changed or deleted

    def out(m: ChatMessage) -> dict:
        gone, q, u = m.deleted_at is not None, quoted.get(m.reply_to_id), who[m.user_id]
        mine = m.user_id == ctx.user.id and not m.note
        return {"id": m.id, "note": m.note, "user": _person(u), "mine": mine, "body": "" if gone else m.body,
                "reply": {"id": q.id, "by": who[q.user_id].name, "text": _short(q) or "File"} if q and not gone else None,
                "files": [] if gone else [_file(f) for f in fs.get(m.id, [])], "mentions": [] if gone else m.mentions or [],
                "at": m.created_at.isoformat(), "edited": m.edited_at is not None, "deleted": gone, "pinned": m.pinned_at is not None and not gone,
                "can_edit": mine and not gone and utcnow() - m.created_at < EDIT_FOR,
                "was": (m.first_body or m.body) if keeps and gone else m.first_body if keeps and m.edited_at else None}

    return {"messages": [out(m) for m in ms], "older": above[-1] if above else None, "newer": more,
            "read": {m.user_id: m.read_id for m, _ in ch.members()}}


def _same_file(ctx: Ctx, sha: str) -> str | None:
    """A stored file with the same contents, in Messages or in a client's folder."""
    for t, extra in ((ChatFile, []), (PortalDoc, [PortalDoc.cleared_at.is_(None)])):
        key = ctx.db.scalar(select(t.storage_key).where(t.firm_id == ctx.firm_id, t.sha256 == sha, *extra).limit(1))
        if key and storage.path(key).exists():
            return key
    return None


def _keep(ctx: Ctx, name: str, data: bytes) -> dict:
    kept = files.save(ctx.firm_id, name, data)
    old = _same_file(ctx, kept["sha256"])
    if old:
        files.remove([kept["storage_key"]])
        kept["storage_key"] = storage.again(old)
    return kept


@router.post("/chats/{group_id}/messages")
async def send(group_id: int, body: str = Form(""), reply_to: int | None = Form(None), mentions: list[int] = Form([]), doc_ids: list[int] = Form([]),
               uploads: list[UploadFile] = File([], alias="files"), ctx: Ctx = Depends(_staff)):
    ch = Chat(ctx, group_id, member=True)
    body = body.strip()
    if len(body) > MAX_BODY:
        raise HTTPException(400, f"A message holds at most {MAX_BODY:,} letters. Send the rest as a file.")
    if not body and not uploads and not doc_ids:
        raise HTTPException(400, "Write something or add a file")
    if len(uploads) + len(doc_ids) > MAX_FILES:
        raise HTTPException(400, f"At most {MAX_FILES} files in one message")
    if uploads and folders.full():
        raise HTTPException(507, "The server's storage is full. Ask a firm admin to clear old files.")
    if reply_to is not None:
        ch.message(reply_to)
    docs = []
    if doc_ids:
        docs = list(ctx.db.scalars(select(PortalDoc).where(PortalDoc.id.in_(doc_ids), PortalDoc.client_id == (ch.g.client_id or 0), PortalDoc.cleared_at.is_(None))))
        if len(docs) != len(set(doc_ids)):
            raise HTTPException(404, "One of these files is not in the client's folder any more")
    good = [await files.read(u) for u in uploads]  # all are checked before any is kept
    there = {u.id for _, u in ch.members()}
    m = ch.write(body, reply_to_id=reply_to, mentions=[i for i in dict.fromkeys(mentions) if i in there] or None)
    kept = [_keep(ctx, name, data) for name, data in good]
    for d in docs:
        try:
            kept.append({"filename": d.filename, "storage_key": storage.again(d.storage_key), "sha256": d.sha256, "size": d.size})
        except FileNotFoundError as e:
            raise HTTPException(404, f"{d.filename} is not on the server any more") from e
    for k in kept:
        ctx.db.add(ChatFile(firm_id=ch.g.firm_id, client_id=ch.g.client_id, group_id=ch.g.id, message_id=m.id, **k))
    return {"id": m.id}


class ReadIn(BaseModel):
    last_id: int


@router.post("/chats/{group_id}/read")
def read(group_id: int, body: ReadIn, ctx: Ctx = Depends(_staff)):
    ch = Chat(ctx, group_id)
    if ch.me:
        ch.me.read_id = max(ch.me.read_id, min(body.last_id, ch.last_id()))
    return {"ok": True}


class BodyIn(BaseModel):
    body: str = Field(max_length=MAX_BODY)


def _my_message(ctx: Ctx, group_id: int, message_id: int) -> tuple[Chat, ChatMessage]:
    ch = Chat(ctx, group_id, member=True)
    m = ch.message(message_id)
    if m.user_id != ctx.user.id:
        raise HTTPException(403, "You can change only your own messages")
    if m.deleted_at:
        raise HTTPException(409, "This message was deleted")
    return ch, m


@router.patch("/chats/{group_id}/messages/{message_id}")
def edit(group_id: int, message_id: int, body: BodyIn, ctx: Ctx = Depends(_staff)):
    _, m = _my_message(ctx, group_id, message_id)
    if utcnow() - m.created_at >= EDIT_FOR:
        raise HTTPException(409, "A message can be corrected for 15 minutes. Send a new one instead.")
    text = body.body.strip()
    if not text:
        raise HTTPException(400, "Write something, or delete the message")
    if text != m.body:
        m.first_body = m.body if m.first_body is None else m.first_body
        m.body, m.edited_at = text, utcnow()
    return {"ok": True}


@router.delete("/chats/{group_id}/messages/{message_id}")
def delete(group_id: int, message_id: int, ctx: Ctx = Depends(_staff)):
    """Hidden from everyone in the group. What it said stays for the reporting partner and firm admins in the group."""
    ch, m = _my_message(ctx, group_id, message_id)
    m.deleted_at, m.pinned_at, m.pinned_by = utcnow(), None, None
    ch.log("message_delete", message=m.id)
    return {"ok": True}


class PinIn(BaseModel):
    on: bool


@router.post("/chats/{group_id}/messages/{message_id}/pin")
def pin(group_id: int, message_id: int, body: PinIn, ctx: Ctx = Depends(_staff)):
    m = Chat(ctx, group_id, member=True).message(message_id)
    if m.deleted_at:
        raise HTTPException(409, "This message was deleted")
    m.pinned_at, m.pinned_by = (utcnow(), ctx.user.id) if body.on else (None, None)
    return {"ok": True}


# ---- files ----------------------------------------------------------------------------------------------------------
def _chat_file(ctx: Ctx, file_id: int) -> tuple[Chat, ChatFile]:
    f = ctx.db.get(ChatFile, file_id)
    if f is None:
        raise HTTPException(404, "File not found")
    ch = Chat(ctx, f.group_id)
    if ch.message(f.message_id).deleted_at:
        raise HTTPException(404, "This message was deleted")
    return ch, f


@router.get("/files/{file_id}")
def file(file_id: int, ctx: Ctx = Depends(_staff)):
    ch, f = _chat_file(ctx, file_id)
    out = files.send(f.filename, f.storage_key)
    ch.log("file_download", filename=f.filename)
    return out


@router.get("/chats/{group_id}/client-files")
def client_files(group_id: int, q: str = "", ctx: Ctx = Depends(_staff)):
    """What is in the client's folders and Master Documents, to send in their group without uploading it again."""
    ch = Chat(ctx, group_id, member=True)
    if not ch.client:
        return []
    rows = select(PortalDoc).where(PortalDoc.client_id == ch.client.id, PortalDoc.cleared_at.is_(None))
    for w in q.split()[:8]:
        rows = rows.where(or_(PortalDoc.filename.icontains(w, autoescape=True), PortalDoc.title.icontains(w, autoescape=True)))
    tree = {f.id: f for f in folders.all_of(ctx.db, ch.client.id)}
    return [{"id": d.id, "filename": d.filename, "size": d.size, "at": d.created_at.isoformat(),
             "where": " / ".join(folders.path_of(tree, d.folder_id)) if d.folder_id else d.category or "Sent by the client"}
            for d in ctx.db.scalars(rows.order_by(PortalDoc.id.desc()).limit(60))]


class SaveIn(BaseModel):
    to: str  # master | bills | sales
    category: str = "Other"
    title: str = Field("", max_length=200)
    admin_only: bool = True
    org_id: int | None = None


@router.post("/files/{file_id}/save")
def save(file_id: int, body: SaveIn, ctx: Ctx = Depends(_staff)):
    """Puts a file from a client's group in the client's Master Documents, or into Bills or Sales."""
    ch, f = _chat_file(ctx, file_id)
    c = ch.client
    if c is None:
        raise HTTPException(400, "Only a file in a client's group can be saved to the client")
    if body.to in (f.saved_to or []):
        raise HTTPException(409, "This file was already saved there")
    out: dict = {"ok": True}
    if body.to == "master":
        require_any(ctx, c.id, "prepare")
        if body.category not in view.CATEGORIES:
            raise HTTPException(400, "Pick a type from the list")
        files.load(f.storage_key)  # it is still there and reads
        d = PortalDoc(firm_id=c.firm_id, client_id=c.id, category=body.category, title=(body.title.strip() or f.filename)[:200], admin_only=body.admin_only,
                      uploaded_by=ctx.user.id, filename=f.filename, storage_key=storage.again(f.storage_key), sha256=f.sha256, size=f.size)
        ctx.db.add(d)
        ctx.db.flush()
        audit(ctx.db, ctx.user, "portal_doc.add", "portal_doc", d.id, client_id=c.id,
              after={"title": d.title, "filename": d.filename, "category": d.category, "admin_only": d.admin_only, "sha256": d.sha256, "from": "messages"})
    elif body.to in MODULES:
        module, kinds = MODULES[body.to]
        require(ctx, c.id, body.to, "prepare")
        if PurePath(f.filename).suffix.lower() not in kinds:
            raise HTTPException(400, f"This kind of file can't be read in {body.to.title()}")
        orgs = list(ctx.db.scalars(select(Org).where(Org.client_id == c.id).order_by(Org.id)))
        org = next((o for o in orgs if o.id == body.org_id), None) if body.org_id else orgs[0] if len(orgs) == 1 else None
        if org is None:
            raise HTTPException(400, "Choose the company's books" if orgs else f"{c.name} has no books connected yet. Connect them first.")
        name = f"{ch.g.name}: {f.filename}"[:200]
        batch = module.start_batch(ctx, c.id, org, name, [(f.filename, files.load(f.storage_key))], [])
        set_tenant(ctx.db, ctx.user.firm_id, ctx.is_platform_admin)  # the batch was committed
        out["batch_id"] = batch["id"]
        f = ctx.db.get(ChatFile, file_id)
    else:
        raise HTTPException(400, "Choose Master Documents, Bills or Sales")
    f.saved_to = [*(f.saved_to or []), body.to]
    return out


# ---- search ---------------------------------------------------------------------------------------------------------
@router.get("/search")
def search(q: str = "", client_id: int | None = None, user_id: int | None = None, group_id: int | None = None, since: datetime | None = None,
           only: str = "", ctx: Ctx = Depends(_staff)):
    """Messages holding every word asked for, in what was written or in a file's name. Only in this person's conversations."""
    words = q.split()[:8]
    if not words and not client_id and not user_id:
        return {"hits": [], "more": False}
    rows = (_open_to(ctx, ChatMessage).join(ChatMessage, ChatMessage.group_id == ChatGroup.id)
            .where(_SEEN, ChatMessage.note.is_(False), ChatMessage.deleted_at.is_(None)))
    mine = select(ChatFile.id).where(ChatFile.message_id == ChatMessage.id).correlate(ChatMessage)
    for w in words:
        named = mine.where(ChatFile.filename.icontains(w, autoescape=True)).exists()
        rows = rows.where(named if only == "files" else or_(ChatMessage.body.icontains(w, autoescape=True), named))
    if only == "files":
        rows = rows.where(mine.exists())
    for col, v in ((ChatGroup.client_id, client_id), (ChatMessage.user_id, user_id), (ChatGroup.id, group_id)):
        if v is not None:
            rows = rows.where(col == v)
    if since is not None:
        rows = rows.where(ChatMessage.created_at >= since)
    found = ctx.db.execute(rows.order_by(ChatMessage.id.desc()).limit(PAGE + 1)).all()
    who = _people(ctx)
    fs: dict[int, list[ChatFile]] = {}
    for f in ctx.db.scalars(select(ChatFile).where(ChatFile.message_id.in_([r[0].id for r in found] or [0])).order_by(ChatFile.id)):
        fs.setdefault(f.message_id, []).append(f)

    def group_name(g: ChatGroup) -> str:
        if not g.direct_key:
            return g.name
        return who[next(int(i) for i in g.direct_key.split("-") if int(i) != ctx.user.id)].name

    return {"more": len(found) > PAGE,
            "hits": [{"id": m.id, "group_id": g.id, "group": group_name(g), "kind": "direct" if g.direct_key else "client" if g.client_id else "staff",
                      "client": c.name if c else None, "by": _person(who[m.user_id]), "text": m.body[:600], "at": m.created_at.isoformat(),
                      "files": [_file(f) for f in fs.get(m.id, [])]} for m, g, _, c in found[:PAGE]]}
