"""Messages, the staff's side: one to one, staff groups, and groups about one client. A client's own people are only in
groups made with them (with_client); their side is app.api.portal_messages.

Who sees a conversation: its members, and for a client's groups also that client's reporting partner. Either way a
client's group opens only for staff who have access to the client. A firm admin gets no more than anyone else.

A WhatsApp conversation (app.portal.wachat) has no members to choose: it is of all staff with access to the client."""

from datetime import datetime
from pathlib import PurePath

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select

from app.api.portal_files import MODULES
from app.core.audit import audit
from app.core.db import set_tenant
from app.core.deps import Ctx, current_ctx, require, require_any, visible_client_ids, with_access
from app.core.storage import storage
from app.models import ChatFile, ChatGroup, ChatMember, ChatMessage, Client, ClientContact, Firm, Org, PortalDoc, User, WaAccount, utcnow
from app.portal import chat, files, folders, inbound, view, wachat, watemplates

router = APIRouter(prefix="/api/messages", tags=["messages"])
MAX_PEOPLE = 100


def _staff(ctx: Ctx = Depends(current_ctx)) -> Ctx:
    if ctx.firm_id is None:
        raise HTTPException(400, "Platform admins act inside a firm; sign in as a firm user")
    return ctx


def _whatsapp(ctx: Ctx) -> None:
    """The WhatsApp conversations this person has come to have, by getting access to a client."""
    ids = visible_client_ids(ctx)
    q = select(ChatGroup).where(ChatGroup.firm_id == ctx.firm_id, ChatGroup.wa_phone.isnot(None), ChatGroup.wa_off.is_(False),
                                ~select(ChatMember.id).where(ChatMember.group_id == ChatGroup.id, ChatMember.user_id == ctx.user.id).exists())
    new = list(ctx.db.scalars(q if ids is None else q.where(ChatGroup.client_id.in_(ids or [0]))))
    for g in new:
        ctx.db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"chat-in:{g.id}:{ctx.user.id}"))))  # their other tab may do the same
        wachat.let_in(ctx.db, g, {ctx.user.id})


def _open_to(ctx: Ctx, *cols):
    """Rows of the conversations this person may open, with their membership (none for the reporting partner)."""
    q = (select(*cols, ChatGroup, ChatMember, Client).select_from(ChatGroup)
         .outerjoin(ChatMember, and_(ChatMember.group_id == ChatGroup.id, ChatMember.user_id == ctx.user.id, ChatMember.left_at.is_(None)))
         .outerjoin(Client, Client.id == ChatGroup.client_id)
         .where(ChatGroup.firm_id == ctx.firm_id, or_(ChatMember.id.isnot(None), Client.partner_id == ctx.user.id), ChatGroup.wa_off.is_(False)))
    if not ctx.is_firm_admin:
        q = q.where(or_(ChatGroup.wa_phone.is_(None), ChatGroup.client_id.isnot(None)))
    ids = visible_client_ids(ctx)
    return q if ids is None else q.where(or_(ChatGroup.client_id.is_(None), ChatGroup.client_id.in_(ids or [0])))


# A partner sees everything in a client's group; a member, what came after they joined.
_SEEN = or_(Client.partner_id == ChatMember.user_id, ChatMember.id.is_(None), ChatMessage.id > ChatMember.after_id)


class Chat:
    """One conversation as this person has it."""

    def __init__(self, ctx: Ctx, group_id: int, *, member: bool = False):
        _whatsapp(ctx)
        row = ctx.db.execute(_open_to(ctx).where(ChatGroup.id == group_id)).first()
        if row is None:
            raise HTTPException(404, "This conversation is not open to you")
        self.ctx, (self.g, self.me, self.client) = ctx, row
        self.partner = bool(self.client and self.client.partner_id == ctx.user.id)
        if member and self.me is None:
            raise HTTPException(403, "Join this group to write in it")
        self.after = 0 if self.partner else self.me.after_id

    @property
    def kind(self) -> str:
        return _kind(self.g)

    def staff(self) -> list[tuple[ChatMember, User]]:
        return [tuple(r) for r in self.ctx.db.execute(
            select(ChatMember, User).join(User, User.id == ChatMember.user_id)
            .where(ChatMember.group_id == self.g.id, ChatMember.left_at.is_(None)).order_by(User.name)).all()]

    def manages(self) -> bool:
        """The maker, the reporting partner, or a firm admin in the group. Anyone in it, once the maker has left."""
        if self.g.direct_key or self.g.wa_phone:
            return False
        if self.partner or (self.me and (self.ctx.user.role == "firm_admin" or self.g.created_by == self.ctx.user.id)):
            return True
        return self.me is not None and self.g.created_by not in {u.id for _, u in self.staff() if u.is_active}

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

    def log(self, action: str, **after) -> None:
        """What was done, never what was said."""
        audit(self.ctx.db, self.ctx.user, f"messages.{action}", "chat_group", self.g.id, client_id=self.g.client_id, after=after or None)


def _people(ctx: Ctx) -> dict[int, User]:
    return {u.id: u for u in ctx.db.scalars(select(User).where(User.firm_id == ctx.firm_id))}


def _kind(g: ChatGroup) -> str:
    return "whatsapp" if g.wa_phone else "direct" if g.direct_key else "shared" if g.with_client else "client" if g.client_id else "staff"


def _person(u: User) -> dict:
    return {"id": u.id, "name": u.name, "designation": u.designation, "client": False}


def _file(f: ChatFile) -> dict:
    return {**chat.file_out(f), "saved_to": f.saved_to or []}


def _other(g: ChatGroup, me: int) -> int:
    return next(int(i) for i in g.direct_key.split("-") if int(i) != me)


# ---- the list -----------------------------------------------------------------------------------------------------
def _unread(ctx: Ctx):
    """Unread messages for each conversation this person is in."""
    q = _open_to(ctx, func.count(ChatMessage.id).label("n")).join(ChatMessage, ChatMessage.group_id == ChatGroup.id).where(
        ChatMember.id.isnot(None), ChatMessage.id > ChatMember.read_id, ChatMessage.id > ChatMember.after_id,
        ChatMessage.user_id.is_distinct_from(ctx.user.id), or_(ChatMessage.wa_status.is_(None), ChatMessage.wa_status == "in"), ChatMessage.note.is_(False), ChatMessage.deleted_at.is_(None))
    return q.with_only_columns(ChatGroup.id, func.count(ChatMessage.id)).group_by(ChatGroup.id)


@router.get("/unread")
def unread(ctx: Ctx = Depends(_staff)):
    _whatsapp(ctx)
    chat.delivered(ctx.db, ChatMember.user_id == ctx.user.id)
    return {"count": sum(n for _, n in ctx.db.execute(_unread(ctx)).all())}


@router.get("/people")
def people(client_id: int | None = None, with_client: bool = False, ctx: Ctx = Depends(_staff)):
    """The staff one can write to; for a client's group, those with access to the client, and the client's own people if asked."""
    us = [u for u in _people(ctx).values() if u.is_active]
    if client_id is not None:
        require_any(ctx, client_id, "view")
        c = ctx.db.get(Client, client_id)
        may = with_access(ctx.db, c)
        us = [u for u in us if u.id in may]
        theirs = chat.clients_people(ctx.db, c.id).values() if with_client else []
        return [*({"id": -u.id, "name": u.name, "designation": f"Client {lv}", "client": True, "partner": False, "waiting": not u.password_hash} for u, lv in theirs),
                *({**_person(u), "partner": u.id == c.partner_id} for u in sorted(us, key=lambda u: u.name.lower()))]
    return [{**_person(u), "partner": False} for u in sorted(us, key=lambda u: u.name.lower())]


@router.get("/chats")
def chats(ctx: Ctx = Depends(_staff)):
    _whatsapp(ctx)
    chat.delivered(ctx.db, ChatMember.user_id == ctx.user.id)
    rows = [(g, m, c) for g, m, c in ctx.db.execute(_open_to(ctx)).all()]
    ids = [g.id for g, _, _ in rows] or [0]
    new = dict(ctx.db.execute(_unread(ctx)).all())
    newest = select(func.max(ChatMessage.id)).where(ChatMessage.group_id.in_(ids), ChatMessage.note.is_(False)).group_by(ChatMessage.group_id)
    last = {m.group_id: m for m in ctx.db.scalars(select(ChatMessage).where(ChatMessage.id.in_(newest)))}
    with_file = dict(ctx.db.execute(select(ChatFile.message_id, func.min(ChatFile.filename)).where(ChatFile.message_id.in_([m.id for m in last.values()] or [0]))
                                    .group_by(ChatFile.message_id)).all())
    who = chat.names(ctx.db, ctx.firm_id)
    tick = chat.ticks(ctx.db, [g for g, _, _ in rows if g.id in last and last[g.id].user_id == ctx.user.id and not g.wa_phone])
    out = []
    for g, me, c in rows:
        partner = bool(c and c.partner_id == ctx.user.id)
        m = last.get(g.id)
        if m and not partner and m.id <= me.after_id:
            m = None
        other = None
        if g.direct_key:
            other = who.get(_other(g, ctx.user.id))
        out.append({"id": g.id, "kind": _kind(g),
                    "name": other["name"] if other else g.name, "designation": other["designation"] if other else None,
                    "client_id": g.client_id, "client": c.name if c else None, "joined": me is not None, "unread": new.get(g.id, 0),
                    "last": {"by": who[chat.key(m)]["name"], "from_client": who[chat.key(m)]["client"], "mine": m.user_id == ctx.user.id, "text": chat.short(m, 100) or with_file.get(m.id) or (m.wa_note or "").split(".")[0],
                             "at": m.created_at.isoformat(), "tick": tick(m) if m.user_id == ctx.user.id and not m.deleted_at else None} if m else None,
                    "at": (m.created_at if m else g.created_at).isoformat()})
    return sorted(out, key=lambda x: x["at"], reverse=True)


# ---- making and changing groups -------------------------------------------------------------------------------------
class ChatIn(BaseModel):
    user_ids: list[int] = Field(min_length=1, max_length=MAX_PEOPLE)
    direct: bool = False
    name: str = Field("", max_length=80)
    client_id: int | None = None
    with_client: bool = False  # the client's own people are in it and see everything


def _choose(ctx: Ctx, ids: list[int], client: Client | None, with_client: bool = False) -> list[dict]:
    """The people of these numbers (see app.portal.chat), if each may be in such a group."""
    ids = [i for i in dict.fromkeys(ids) if i != ctx.user.id]
    staff = _people(ctx)
    may = with_access(ctx.db, client) if client else None
    theirs = chat.clients_people(ctx.db, client.id) if client and with_client else {}
    out, no = [], []
    for i in ids:
        if i < 0:
            if -i not in theirs:
                raise HTTPException(400, "A client's person can be only in a group made with that client, and needs a login for it")
            out.append({"id": i, "name": theirs[-i][0].name})
        elif i not in staff or not staff[i].is_active:
            raise HTTPException(404, "One of these people is not in your firm any more. Reload the page.")
        elif may is not None and i not in may:
            no.append(staff[i].name)
        else:
            out.append({"id": i, "name": staff[i].name})
    if no:
        raise HTTPException(400, f"{', '.join(no)} can't be added: no access to {client.name}")
    return out


def _member(i: int) -> dict:
    return {"user_id": i} if i > 0 else {"portal_user_id": -i}


@router.post("/chats")
def create(body: ChatIn, ctx: Ctx = Depends(_staff)):
    client = None
    if body.client_id is not None:
        require_any(ctx, body.client_id, "view")
        client = ctx.db.get(Client, body.client_id)
    if body.with_client and client is None:
        raise HTTPException(400, "Choose the client")
    us = _choose(ctx, body.user_ids, client, body.with_client)
    if body.with_client and not any(u["id"] < 0 for u in us):
        raise HTTPException(400, "Choose at least one person from the client")
    if not us:
        raise HTTPException(400, "Choose at least one other person")
    if body.direct:
        if len(us) != 1 or client:
            raise HTTPException(400, "A one-to-one conversation is with one person")
        a, b = sorted((ctx.user.id, us[0]["id"]))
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
        g = ChatGroup(firm_id=ctx.firm_id, client_id=client.id if client else None, with_client=body.with_client, name=name, created_by=ctx.user.id)
    ctx.db.add(g)
    ctx.db.flush()
    for i in [ctx.user.id, *(u["id"] for u in us)]:
        ctx.db.add(ChatMember(firm_id=g.firm_id, client_id=g.client_id, group_id=g.id, **_member(i)))
    ctx.db.flush()
    if not body.direct:
        ch = Chat(ctx, g.id)
        ch.write(f"{ctx.user.name} made this group with {', '.join(u["name"] for u in us)}", note=True)
        ch.log("group_create", name=g.name, with_client=g.with_client, people=[ctx.user.id, *(u["id"] for u in us)])
    return {"id": g.id}


@router.get("/chats/{group_id}")
def detail(group_id: int, ctx: Ctx = Depends(_staff)):
    ch = Chat(ctx, group_id)
    g, c = ch.g, ch.client
    seen = (ChatMessage.group_id == g.id, ChatMessage.id > ch.after, ChatMessage.deleted_at.is_(None))
    who = chat.names(ctx.db, ctx.firm_id)
    pins = ctx.db.scalars(select(ChatMessage).where(*seen, ChatMessage.pinned_at.isnot(None)).order_by(ChatMessage.pinned_at.desc()).limit(20))
    fs = ctx.db.execute(select(ChatFile, ChatMessage).join(ChatMessage, ChatMessage.id == ChatFile.message_id).where(*seen)
                        .order_by(ChatFile.id.desc()).limit(200)).all()
    may = with_access(ctx.db, c) if c else None
    active = {u.id for u in _people(ctx).values() if u.is_active}
    theirs = chat.clients_people(ctx.db, c.id) if g.with_client else {}

    def member(m: ChatMember) -> dict:
        i = chat.key(m)
        if i < 0:
            u, lv = theirs.get(-i, (None, None))
            return {**who[i], "designation": f"Client {lv}" if lv else None, "partner": False, "read_id": m.read_id, "off": u is None,
                    "waiting": bool(u and not u.password_hash)}
        return {**who[i], "partner": bool(c and c.partner_id == i), "read_id": m.read_id, "off": i not in active or bool(may is not None and i not in may)}

    return {"id": g.id, "kind": ch.kind, "name": who[_other(g, ctx.user.id)]["name"] if g.direct_key else g.name,
            "client_id": g.client_id, "client": c.name if c else None, "joined": ch.me is not None, "manages": ch.manages(),
            "wa": _wa(ctx, ch) if g.wa_phone else None,
            "members": sorted(([{**who[chat.WA - g.id], "designation": wachat.number(g.wa_phone), "partner": False, "read_id": 0, "off": False}] if g.wa_phone else [])
                              + [x for m in chat.members(ctx.db, g) if not (x := member(m))["off"] or not g.wa_phone], key=lambda x: (not x["client"], x["name"].lower())),
            "pins": [{"id": m.id, "text": chat.short(m) or "File", "by": who[chat.key(m)]["name"], "at": m.created_at.isoformat()} for m in pins],
            "files": [{**_file(f), "message_id": m.id, "by": who[chat.key(m)]["name"], "at": m.created_at.isoformat()} for f, m in fs]}


def _wa(ctx: Ctx, ch: Chat) -> dict:
    g, until = ch.g, wachat.open_until(ch.g)
    names = {}
    if g.client_id is None:
        ids = inbound.owners(ctx.db, ctx.firm_id, g.wa_phone, "whatsapp")
        names = dict(ctx.db.execute(select(Client.id, Client.name).where(Client.id.in_(ids or [0]))).all())
    return {"number": wachat.number(g.wa_phone), "until": until.isoformat() if until else None, "last_in": g.wa_last_in.isoformat() if g.wa_last_in else None,
            "options": [{"id": i, "name": n} for i, n in names.items()], "connected": ctx.db.scalar(select(WaAccount.id).where(WaAccount.firm_id == ctx.firm_id)) is not None}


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


def _let_in(ch: Chat, person: int, after: int) -> bool:
    who = _member(person)
    m = ch.ctx.db.scalar(select(ChatMember).filter_by(group_id=ch.g.id, **who))
    if m and m.left_at is None:
        return False
    if m is None:
        m = ChatMember(firm_id=ch.g.firm_id, client_id=ch.g.client_id, group_id=ch.g.id, **who)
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
    us = _choose(ctx, body.user_ids, ch.client, ch.g.with_client)
    if len(chat.members(ctx.db, ch.g)) + len(us) > MAX_PEOPLE:
        raise HTTPException(400, f"A group holds at most {MAX_PEOPLE} people")
    after = 0 if body.show_old else chat.last_id(ctx.db, ch.g)
    new = [u for u in us if _let_in(ch, u["id"], after)]
    if new:
        ch.write(f"{ctx.user.name} added {', '.join(u["name"] for u in new)}", note=True)
        ch.log("member_add", people=[u["id"] for u in new], show_old=body.show_old)
    return {"added": len(new)}


@router.post("/chats/{group_id}/join")
def join(group_id: int, ctx: Ctx = Depends(_staff)):
    """The reporting partner going into one of their client's groups."""
    ch = Chat(ctx, group_id)
    if ch.me is None:
        _let_in(ch, ctx.user.id, 0)
        ch = Chat(ctx, group_id)
        ch.me.read_id = chat.last_id(ctx.db, ch.g)
        ch.write(f"{ctx.user.name} joined as the reporting partner", note=True)
        ch.log("member_join")
    return {"ok": True}


@router.delete("/chats/{group_id}/members/{person}")
def remove(group_id: int, person: int, ctx: Ctx = Depends(_staff)):
    leaving = person == ctx.user.id
    ch = Chat(ctx, group_id, member=True) if leaving else _managed(ctx, group_id)
    if ch.g.direct_key or ch.g.wa_phone:
        raise HTTPException(400, "This conversation has no members to change")
    m = next((m for m in chat.members(ctx.db, ch.g) if chat.key(m) == person), None)
    if m is None:
        raise HTTPException(404, "This person is not in the group")
    name = chat.names(ctx.db, ctx.firm_id)[person]["name"]
    ch.write(f"{ctx.user.name} left" if leaving else f"{ctx.user.name} removed {name}", note=True)
    m.left_at = utcnow()
    ch.log("member_leave" if leaving else "member_remove", person=person)
    return {"ok": True}


# ---- messages -------------------------------------------------------------------------------------------------------
@router.get("/chats/{group_id}/messages")
def messages(group_id: int, start: int | None = None, ctx: Ctx = Depends(_staff)):
    ch = Chat(ctx, group_id)
    keeps = ch.partner or ctx.user.role == "firm_admin"
    return {**chat.page(ctx.db, ch.g, ch.after, start, ctx.user.id, chat.names(ctx.db, ctx.firm_id), for_firm=True, keeps=keeps),
            "read": {chat.key(m): m.read_id for m in chat.members(ctx.db, ch.g)}}


@router.post("/chats/{group_id}/messages")
def send(group_id: int, background: BackgroundTasks, body: str = Form(""), reply_to: int | None = Form(None), mentions: list[int] = Form([]), doc_ids: list[int] = Form([]),
               uploads: list[UploadFile] = File([], alias="files"), ctx: Ctx = Depends(_staff)):
    ch = Chat(ctx, group_id, member=True)
    body = chat.check(body, len(uploads) + len(doc_ids), len(uploads))
    if reply_to is not None:
        ch.message(reply_to)
    docs = []
    if doc_ids:
        docs = list(ctx.db.scalars(select(PortalDoc).where(PortalDoc.id.in_(doc_ids), PortalDoc.client_id == (ch.g.client_id or 0), PortalDoc.cleared_at.is_(None))))
        if len(docs) != len(set(doc_ids)):
            raise HTTPException(404, "One of these files is not in the client's folder any more")
        if (ch.g.with_client or ch.g.wa_phone) and any(d.admin_only for d in docs):
            raise HTTPException(400, "This file is only for the client's admin, who finds it in their Master Documents or folders. The whole group would see it here.")
    good = chat.read_all(uploads)
    if ch.g.wa_phone:
        return _send_whatsapp(ch, background, body, reply_to, good, docs)
    there = {chat.key(m) for m in chat.members(ctx.db, ch.g)}
    m = ch.write(body, reply_to_id=reply_to, mentions=[i for i in dict.fromkeys(mentions) if i in there] or None)
    chat.attach(ctx.db, m, _keep(ctx, good, docs))
    return {"id": m.id}


def _keep(ctx: Ctx, good: list[tuple[str, bytes]], docs: list[PortalDoc]) -> list[dict]:
    kept = [chat.keep(ctx.db, ctx.firm_id, name, data) for name, data in good]
    for d in docs:
        try:
            kept.append({"filename": d.filename, "storage_key": storage.again(d.storage_key), "sha256": d.sha256, "size": d.size})
        except FileNotFoundError as e:
            raise HTTPException(404, f"{d.filename} is not on the server any more") from e
    return kept


# ---- WhatsApp ---------------------------------------------------------------------------------------------------------
def _can_send(ch: Chat, *, free: bool = True) -> WaAccount:
    a = ch.ctx.db.scalar(select(WaAccount).where(WaAccount.firm_id == ch.g.firm_id))
    if a is None:
        raise HTTPException(409, "The office WhatsApp number is not connected. A firm admin connects it under Connect.")
    if ch.g.client_id is None:
        raise HTTPException(409, "Choose the client first")
    if free and not wachat.open_until(ch.g):
        raise HTTPException(409, "24 hours have passed since their last message. Send a ready message first.")
    return a


def _hand_over(ch: Chat, background: BackgroundTasks, ids: list[int]) -> dict:
    ch.ctx.db.commit()  # kept before it goes, so that nothing is sent without a trace
    background.add_task(wachat.deliver, ch.g.firm_id, ids)
    return {"id": ids[-1]}


def _send_whatsapp(ch: Chat, background: BackgroundTasks, body: str, reply_to: int | None, good: list, docs: list[PortalDoc]) -> dict:
    """WhatsApp takes one file in a message, so each goes as its own; the words stand with the first."""
    _can_send(ch)
    if len(body) > wachat.MAX_TEXT:
        raise HTTPException(400, f"WhatsApp takes at most {wachat.MAX_TEXT:,} letters in one message")
    for name in [*(n for n, _ in good), *(d.filename for d in docs)]:
        if PurePath(name).suffix.lower() not in wachat.TYPES:
            raise HTTPException(400, f"WhatsApp doesn't take {name}. Send it as a PDF, photo (JPG or PNG), Word or Excel file.")
    kept = _keep(ch.ctx, good, docs)
    alone = len(body) > wachat.MAX_CAPTION or not kept
    parts = [*([(body, None)] if alone else []), *(("" if n or alone else body, k) for n, k in enumerate(kept))]
    ids = []
    for n, (words, k) in enumerate(parts):
        m = ch.write(words, reply_to_id=reply_to if n == 0 else None, wa_status="wait", wa_at=utcnow())
        chat.attach(ch.ctx.db, m, [k] if k else [])
        ids.append(m.id)
    return _hand_over(ch, background, ids)


@router.post("/chats/{group_id}/messages/{message_id}/again")
def send_again(group_id: int, message_id: int, background: BackgroundTasks, ctx: Ctx = Depends(_staff)):
    ch = Chat(ctx, group_id, member=True)
    m = ch.message(message_id)
    _can_send(ch, free=not m.wa_template)
    m = ctx.db.scalar(select(ChatMessage).where(ChatMessage.id == m.id).with_for_update().execution_options(populate_existing=True))
    if m.wa_status != "failed" or m.user_id is None:
        raise HTTPException(409, "Only one that did not go can be sent again")
    m.wa_status, m.wa_note, m.wa_at, m.wa_id, m.wa_req = "wait", None, utcnow(), None, None
    return _hand_over(ch, background, [m.id])


@router.get("/chats/{group_id}/ready")
def ready(group_id: int, ctx: Ctx = Depends(_staff)):
    """The ready messages WhatsApp has approved, and what the app fills in by itself."""
    ch = Chat(ctx, group_id, member=True)
    a = _can_send(ch, free=False)
    ts = watemplates.all_of(ctx.db, ctx.firm_id)
    watemplates.refresh(ctx.db, a, ts)
    own = _own_values(ch)
    return {"values": own, "messages": [{"id": t.id, "title": t.title, "hint": t.hint, "body": t.body, "ask": [b for b in watemplates.blanks(t.body) if b.lower() not in own]}
                                        for t in ts if t.status == "approved"], "waiting": sum(t.status == "pending" for t in ts)}


def _own_values(ch: Chat) -> dict[str, str]:
    own = {"company": ch.client.name if ch.client else "", "staff": ch.ctx.user.name, "firm": ch.ctx.db.get(Firm, ch.g.firm_id).name,
           "name": "" if ch.g.name.startswith("+") else ch.g.name}
    return {k: v for k, v in own.items() if v}


class ReadySendIn(BaseModel):
    template_id: int
    values: dict[str, str] = Field({}, max_length=20)


@router.post("/chats/{group_id}/ready")
def send_ready(group_id: int, body: ReadySendIn, background: BackgroundTasks, ctx: Ctx = Depends(_staff)):
    ch = Chat(ctx, group_id, member=True)
    _can_send(ch, free=False)
    t = next((t for t in watemplates.all_of(ctx.db, ctx.firm_id) if t.id == body.template_id and t.status == "approved"), None)
    if t is None:
        raise HTTPException(409, "WhatsApp has not approved this message. Choose another.")
    text, values = watemplates.fill(t, {**{k.lower(): v for k, v in body.values.items()}, **_own_values(ch)})
    m = ch.write(text, wa_status="wait", wa_at=utcnow(), wa_template={"name": t.name, "namespace": t.namespace, "values": values})
    return _hand_over(ch, background, [m.id])


@router.get("/whatsapp/people")
def whatsapp_people(client_id: int, ctx: Ctx = Depends(_staff)):
    """The client's saved contacts with a mobile number."""
    require_any(ctx, client_id, "view")
    ks = ctx.db.scalars(select(ClientContact).where(ClientContact.client_id == client_id, ClientContact.mobile.isnot(None)).order_by(ClientContact.name))
    return {"connected": ctx.db.scalar(select(WaAccount.id).where(WaAccount.firm_id == ctx.firm_id)) is not None,
            "people": [{"id": k.id, "name": k.name, "number": wachat.number(k.mobile)} for k in ks]}


class WhatsAppStartIn(BaseModel):
    contact_id: int


@router.post("/whatsapp")
def whatsapp_start(body: WhatsAppStartIn, ctx: Ctx = Depends(_staff)):
    """Opens the conversation with a saved contact. Nothing is sent by this."""
    k = ctx.db.get(ClientContact, body.contact_id)
    if k is None or not k.mobile:
        raise HTTPException(404, "Contact not found")
    require_any(ctx, k.client_id, "view")
    wachat.lock(ctx.db, ctx.firm_id, k.mobile)
    g = wachat.start(ctx.db, ctx.firm_id, k.mobile, k.name)
    if g.client_id is None:
        wachat.link(ctx.db, g, k.client_id)
    ids = visible_client_ids(ctx)
    if ids is not None and g.client_id not in ids:
        raise HTTPException(409, "This number already has a conversation under another client, which you can't open. Ask a firm admin.")
    return {"id": g.id}


class ClientIn(BaseModel):
    client_id: int


@router.post("/chats/{group_id}/client")
def whatsapp_client(group_id: int, body: ClientIn, ctx: Ctx = Depends(_staff)):
    """Says whose number it is. The number is saved with the client's contacts, and files that waited go to their folder."""
    ch = Chat(ctx, group_id)
    g = ch.g
    if not g.wa_phone:
        raise HTTPException(400, "Only a WhatsApp conversation can be given to a client")
    require_any(ctx, body.client_id, "prepare")
    c = ctx.db.get(Client, body.client_id)
    if c.firm_id != g.firm_id:
        raise HTTPException(404, "Client not found")
    before = g.client_id
    if before == c.id:
        return {"ok": True, "files": 0}
    if before:
        require_any(ctx, before, "prepare")
    known = select(ClientContact).where(ClientContact.mobile == g.wa_phone)
    if ctx.db.scalar(known.where(ClientContact.client_id == c.id)) is None:
        old = ctx.db.scalar(known.where(ClientContact.client_id == before)) if before else None
        if old:  # it was put under the wrong client
            old.client_id = c.id
        else:
            ctx.db.add(ClientContact(firm_id=g.firm_id, client_id=c.id, name=g.name[:120], mobile=g.wa_phone, created_by=ctx.user.id))
        ctx.db.flush()
    wachat.link(ctx.db, g, c.id)
    todo = [] if folders.full() else wachat.waiting(ctx.db, g)
    keys = [k for it in todo for k in inbound.assign(ctx.db, it, c, ctx.user)]
    keys += wachat.filed(ctx.db, g)
    audit(ctx.db, ctx.user, "messages.whatsapp_client", "chat_group", g.id, client_id=c.id, before={"client_id": before}, after={"number": g.wa_phone, "client": c.name})
    out = {"ok": True, "files": sum(it.added or 0 for it in todo)}
    ctx.db.commit()  # the held copies go only once the filed ones are saved
    files.remove(keys)
    return out


@router.post("/chats/{group_id}/not-client")
def whatsapp_not_client(group_id: int, ctx: Ctx = Depends(_staff)):
    """Hides it, and keeps nothing more that this number writes. Saving the number as a client's contact brings it back."""
    ch = Chat(ctx, group_id)
    if not ch.g.wa_phone or ch.g.client_id:
        raise HTTPException(400, "This is a client's conversation")
    ch.g.wa_off = True
    ch.log("whatsapp_not_client", number=ch.g.wa_phone)
    return {"ok": True}


class ReadIn(BaseModel):
    last_id: int


@router.post("/chats/{group_id}/read")
def read(group_id: int, body: ReadIn, ctx: Ctx = Depends(_staff)):
    ch = Chat(ctx, group_id)
    if ch.me:
        ch.me.read_id = max(ch.me.read_id, min(body.last_id, chat.last_id(ctx.db, ch.g)))
    return {"ok": True}


class BodyIn(BaseModel):
    body: str = Field(max_length=chat.MAX_BODY)


def _my_message(ctx: Ctx, group_id: int, message_id: int) -> tuple[Chat, ChatMessage]:
    ch = Chat(ctx, group_id, member=True)
    return ch, chat.own(ch.message(message_id), ctx.user.id)


@router.patch("/chats/{group_id}/messages/{message_id}")
def edit(group_id: int, message_id: int, body: BodyIn, ctx: Ctx = Depends(_staff)):
    chat.correct(_my_message(ctx, group_id, message_id)[1], body.body)
    return {"ok": True}


@router.delete("/chats/{group_id}/messages/{message_id}")
def delete(group_id: int, message_id: int, ctx: Ctx = Depends(_staff)):
    ch, m = _my_message(ctx, group_id, message_id)
    chat.hide(m)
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
    if ch.g.with_client:  # what only the client's admin may see isn't for the whole group
        rows = rows.where(PortalDoc.admin_only.is_(False))
    for w in q.split()[:8]:
        rows = rows.where(or_(PortalDoc.filename.icontains(w, autoescape=True), PortalDoc.title.icontains(w, autoescape=True)))
    tree = {f.id: f for f in folders.all_of(ctx.db, ch.client.id)}
    return [{"id": d.id, "filename": d.filename, "size": d.size, "at": d.created_at.isoformat(),
             "where": " / ".join(folders.path_of(tree, d.folder_id)) if d.folder_id else d.category or "Sent by the client"}
            for d in ctx.db.scalars(rows.order_by(PortalDoc.id.desc()).limit(60))]


class SaveIn(BaseModel):
    to: str  # master | folder | bills | sales
    category: str = "Other"
    title: str = Field("", max_length=200)
    admin_only: bool = True
    org_id: int | None = None


@router.post("/files/{file_id}/save")
def save(file_id: int, body: SaveIn, ctx: Ctx = Depends(_staff)):
    """Puts a file from a client's group in the client's Master Documents or folders, or into Bills or Sales."""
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
    elif body.to == "folder":
        require_any(ctx, c.id, "prepare")
        m = ctx.db.get(ChatMessage, f.message_id)
        if m.portal_user_id is None and m.wa_status != "in":
            raise HTTPException(400, "Only what the client sent goes into their own folder")
        into = folders.get_or_make(ctx.db, c, inbound.month_folder(ctx.db, c), "Sent in Messages", private=True)

        def note(d: PortalDoc, _) -> None:
            files.remove([d.storage_key])  # kept once
            d.storage_key = storage.again(f.storage_key)
            audit(ctx.db, ctx.user, "portal_doc.add", "portal_doc", d.id, client_id=c.id, after={"filename": d.filename, "sha256": d.sha256, "from": "messages"})

        folders.put(ctx.db, into, [(f.filename, files.load(f.storage_key))], note,
                    **({"via": "whatsapp", "sender": ch.g.wa_phone} if ch.g.wa_phone else {"uploaded_by_portal": m.portal_user_id}))
        out["folder_id"] = into.id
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
        raise HTTPException(400, "Choose where to save it")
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
    for col, v in ((ChatGroup.client_id, client_id), (ChatMessage.user_id, user_id if user_id is None or user_id > 0 else None),
                   (ChatMessage.portal_user_id, -user_id if user_id is not None and user_id < 0 else None), (ChatGroup.id, group_id)):
        if v is not None:
            rows = rows.where(col == v)
    if since is not None:
        rows = rows.where(ChatMessage.created_at >= since)
    found = ctx.db.execute(rows.order_by(ChatMessage.id.desc()).limit(chat.PAGE + 1)).all()
    who = chat.names(ctx.db, ctx.firm_id)
    fs: dict[int, list[ChatFile]] = {}
    for f in ctx.db.scalars(select(ChatFile).where(ChatFile.message_id.in_([r[0].id for r in found] or [0])).order_by(ChatFile.id)):
        fs.setdefault(f.message_id, []).append(f)

    def group_name(g: ChatGroup) -> str:
        if not g.direct_key:
            return g.name
        return who[_other(g, ctx.user.id)]["name"]

    return {"more": len(found) > chat.PAGE,
            "hits": [{"id": m.id, "group_id": g.id, "group": group_name(g), "kind": _kind(g),
                      "client": c.name if c else None, "by": who[chat.key(m)], "text": m.body[:600], "at": m.created_at.isoformat(),
                      "files": [_file(f) for f in fs.get(m.id, [])]} for m, g, _, c in found[:chat.PAGE]]}
