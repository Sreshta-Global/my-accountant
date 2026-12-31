"""What the staff's and the client's side of Messages share.

People are numbered together: one of the staff by their id, one of a client's people by minus theirs, and who writes on
WhatsApp by WA less the conversation's id."""

from collections.abc import Callable, Iterable
from datetime import timedelta

from fastapi import HTTPException, UploadFile
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.deps import with_access
from app.core.storage import storage
from app.models import ChatFile, ChatGroup, ChatMember, ChatMessage, Client, InboundFile, PortalAccess, PortalDoc, PortalUser, User, utcnow
from app.portal import files, folders

PAGE, WINDOW = 50, 300
MAX_BODY, MAX_FILES = 8000, 10
EDIT_FOR = timedelta(minutes=15)
WA, APP = -1_000_000_000, -2_000_000_000  # APP: the app's own reply on WhatsApp


def key(row: ChatMember | ChatMessage) -> int:
    if row.user_id is not None:
        return row.user_id
    if row.portal_user_id is not None:
        return -row.portal_user_id
    return WA - row.group_id if row.wa_status == "in" else APP


def names(db: Session, firm_id: int) -> dict[int, dict]:
    """Everyone who may have written something, by their number."""
    out = {u.id: {"id": u.id, "name": u.name, "designation": u.designation, "client": False} for u in db.scalars(select(User).where(User.firm_id == firm_id))}
    for i, name in db.execute(select(PortalUser.id, PortalUser.name).where(PortalUser.firm_id == firm_id)).all():
        out[-i] = {"id": -i, "name": name, "designation": None, "client": True}
    for i, name in db.execute(select(ChatGroup.id, ChatGroup.name).where(ChatGroup.firm_id == firm_id, ChatGroup.wa_phone.isnot(None))).all():
        out[WA - i] = {"id": WA - i, "name": name, "designation": None, "client": True}
    out[APP] = {"id": APP, "name": "Automatic reply", "designation": None, "client": False}
    return out


def clients_people(db: Session, client_id: int) -> dict[int, tuple[PortalUser, str]]:
    """Who has a login for this client now, and as what."""
    return {u.id: (u, lv) for u, lv in db.execute(
        select(PortalUser, PortalAccess.level).join(PortalAccess, PortalAccess.portal_user_id == PortalUser.id)
        .where(PortalAccess.client_id == client_id, PortalUser.is_active).order_by(PortalUser.name)).all()}


def members(db: Session, g: ChatGroup) -> list[ChatMember]:
    return list(db.scalars(select(ChatMember).where(ChatMember.group_id == g.id, ChatMember.left_at.is_(None)).order_by(ChatMember.id)))


def delivered(db: Session, *mine) -> None:
    """What was sent has reached this person: they have the app open, on whatever page. `mine` picks their memberships."""
    newest = select(func.max(ChatMessage.id)).where(ChatMessage.group_id == ChatMember.group_id).correlate(ChatMember).scalar_subquery()
    # their other tabs do the same at the same moment, and need not wait for each other
    behind = select(ChatMember.id).where(*mine, ChatMember.left_at.is_(None), ChatMember.delivered_id < newest).with_for_update(skip_locked=True)
    ids = list(db.scalars(behind))
    if ids:
        db.execute(update(ChatMember).where(ChatMember.id.in_(ids)).values(delivered_id=newest).execution_options(synchronize_session=False))


def ticks(db: Session, groups: Iterable[ChatGroup]) -> Callable[[ChatMessage], str]:
    """How far a message got: sent, delivered to everyone it was for, or read by all of them. Someone who can't open the
    conversation any more, or joined after it was sent, is not waited for."""
    gs = {g.id: g for g in groups}
    clients = {c.id: with_access(db, c) | {-i for i in clients_people(db, c.id)}
               for c in db.scalars(select(Client).where(Client.id.in_({g.client_id for g in gs.values()} - {None} or {0})))}
    staff = set(db.scalars(select(User.id).where(User.firm_id.in_({g.firm_id for g in gs.values()} or {0}), User.is_active)))
    people: dict[int, list[ChatMember]] = {}
    for m in db.scalars(select(ChatMember).where(ChatMember.group_id.in_(gs or [0]), ChatMember.left_at.is_(None))):
        if key(m) in clients.get(gs[m.group_id].client_id, staff):
            people.setdefault(m.group_id, []).append(m)

    def tick(msg: ChatMessage) -> str:
        if msg.wa_status:
            return "wait" if msg.wa_status == "going" else msg.wa_status
        to = [p for p in people.get(msg.group_id, []) if key(p) != key(msg) and p.after_id < msg.id]
        if not to:
            return "sent"
        return "read" if all(p.read_id >= msg.id for p in to) else "delivered" if all(max(p.delivered_id, p.read_id) >= msg.id for p in to) else "sent"

    return tick


def last_id(db: Session, g: ChatGroup) -> int:
    return db.scalar(select(func.max(ChatMessage.id)).where(ChatMessage.group_id == g.id)) or 0


def short(m: ChatMessage, n: int = 160) -> str:
    return "Deleted message" if m.deleted_at else " ".join(m.body.split())[:n]


def file_out(f: ChatFile) -> dict:
    return {"id": f.id, "filename": f.filename, "size": f.size}


def page(db: Session, g: ChatGroup, after: int, start: int | None, me: int, who: dict[int, dict], *, for_firm: bool, keeps: bool = False) -> dict:
    """The latest messages, or those from `start` on. `older` is where to start for one more page above. What a file was
    saved to is told only to the firm, and what a message said before it was changed or deleted only to who `keeps` that."""
    base = select(ChatMessage).where(ChatMessage.group_id == g.id, ChatMessage.id > after)
    if start is None:
        ms = list(db.scalars(base.order_by(ChatMessage.id.desc()).limit(PAGE)))[::-1]
        more = False
    else:
        ms = list(db.scalars(base.where(ChatMessage.id >= start).order_by(ChatMessage.id).limit(WINDOW + 1)))
        more, ms = len(ms) > WINDOW, ms[:WINDOW]
    above = list(db.scalars(base.with_only_columns(ChatMessage.id).where(ChatMessage.id < ms[0].id).order_by(ChatMessage.id.desc()).limit(PAGE))) if ms else []
    fs: dict[int, list[ChatFile]] = {}
    for f in db.scalars(select(ChatFile).where(ChatFile.message_id.in_([m.id for m in ms] or [0])).order_by(ChatFile.id)):
        fs.setdefault(f.message_id, []).append(f)
    tick = ticks(db, [g])
    quoted = {m.id: m for m in db.scalars(select(ChatMessage).where(ChatMessage.id.in_({m.reply_to_id for m in ms} - {None} or {0}), ChatMessage.id > after))}

    def out(m: ChatMessage) -> dict:
        gone, q = m.deleted_at is not None, quoted.get(m.reply_to_id)
        mine = key(m) == me and not m.note
        d = {"id": m.id, "note": m.note, "user": who[key(m)], "mine": mine, "body": "" if gone else m.body,
             "reply": {"id": q.id, "by": who[key(q)]["name"], "text": short(q) or "File"} if q and not gone else None,
             "files": [] if gone else [{**file_out(f), **({"saved_to": f.saved_to or []} if for_firm else {})} for f in fs.get(m.id, [])],
             "mentions": [] if gone else m.mentions or [], "at": m.created_at.isoformat(), "edited": m.edited_at is not None, "deleted": gone,
             "tick": tick(m) if (mine or m.wa_status not in (None, "in")) and not gone else None,
             "can_edit": mine and not gone and m.wa_status is None and utcnow() - m.created_at < EDIT_FOR}
        if for_firm:
            d["wa_note"] = m.wa_note
            d["pinned"] = m.pinned_at is not None and not gone
            d["was"] = (m.first_body or m.body) if keeps and gone else m.first_body if keeps and m.edited_at else None
        return d

    return {"messages": [out(m) for m in ms], "older": above[-1] if above else None, "newer": more}


def check(body: str, n_files: int, uploads: int) -> str:
    body = body.strip()
    if len(body) > MAX_BODY:
        raise HTTPException(400, f"A message holds at most {MAX_BODY:,} letters. Send the rest as a file.")
    if not body and not n_files:
        raise HTTPException(400, "Write something or add a file")
    if n_files > MAX_FILES:
        raise HTTPException(400, f"At most {MAX_FILES} files in one message")
    if uploads and folders.full():
        raise HTTPException(507, "The server's storage is full, so files can't be sent just now.")
    return body


def read_all(uploads: list[UploadFile]) -> list[tuple[str, bytes]]:
    """All are checked before any is kept. Sending must not be async: it waits for rows that other requests hold (delivered),
    and those could then never finish."""
    return [files.read_now(u) for u in uploads]


def _same_file(db: Session, firm_id: int, sha: str) -> str | None:
    """A stored file with the same contents, in Messages, in a client's folder, or waiting for one."""
    for t, extra in ((ChatFile, []), (InboundFile, []), (PortalDoc, [PortalDoc.cleared_at.is_(None)])):
        k = db.scalar(select(t.storage_key).where(t.firm_id == firm_id, t.sha256 == sha, *extra).limit(1))
        if k and storage.path(k).exists():
            return k
    return None


def keep(db: Session, firm_id: int, name: str, data: bytes) -> dict:
    kept = files.save(firm_id, name, data)
    old = _same_file(db, firm_id, kept["sha256"])
    if old:
        files.remove([kept["storage_key"]])
        kept["storage_key"] = storage.again(old)
    return kept


def attach(db: Session, m: ChatMessage, kept: list[dict]) -> None:
    for k in kept:
        db.add(ChatFile(firm_id=m.firm_id, client_id=m.client_id, group_id=m.group_id, message_id=m.id, **k))


def own(m: ChatMessage, me: int) -> ChatMessage:
    if key(m) != me:
        raise HTTPException(403, "You can change only your own messages")
    if m.wa_status:
        raise HTTPException(409, "What was sent on WhatsApp can't be changed or taken back from here")
    if m.deleted_at:
        raise HTTPException(409, "This message was deleted")
    return m


def correct(m: ChatMessage, text: str) -> None:
    if utcnow() - m.created_at >= EDIT_FOR:
        raise HTTPException(409, "A message can be corrected for 15 minutes. Send a new one instead.")
    text = text.strip()
    if not text:
        raise HTTPException(400, "Write something, or delete the message")
    if text != m.body:
        m.first_body = m.body if m.first_body is None else m.first_body
        m.body, m.edited_at = text, utcnow()


def hide(m: ChatMessage) -> None:
    """From everyone in the group. What it said stays for the reporting partner and firm admins in the group."""
    m.deleted_at, m.pinned_at, m.pinned_by = utcnow(), None, None
