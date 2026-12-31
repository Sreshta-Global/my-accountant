"""WhatsApp in Messages: what a person writes to the office number, the staff's replies, and whose number it is.

Everyone at the firm writes from the one office number, so their name stands above what they write. WhatsApp lets a
business write freely only within 24 hours of the person's last message; otherwise only a ready message (watemplates)."""

import logging
import time
from datetime import timedelta
from pathlib import PurePath
from urllib.parse import quote

import httpx
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import decrypt, encrypt
from app.core.db import db_session
from app.core.deps import with_access
from app.core.storage import storage
from app.models import (
    ChatFile, ChatGroup, ChatMember, ChatMessage, Client, ClientContact, InboundItem, PortalDoc, User, WaAccount, WaMessage, utcnow,
)
from app.portal import chat, files, inbound

log = logging.getLogger(__name__)
SEND = "https://control.msg91.com/api/v5/whatsapp/whatsapp-outbound-message/"
DAY = timedelta(hours=24)
LATE = timedelta(minutes=5)
LINK_FOR = 3600  # seconds a file's link opens, for WhatsApp to fetch it
FILE_LINK = "/api/hooks/whatsapp/file"
MAX_TEXT, MAX_CAPTION = 3800, 900
PHOTO = 5 * 1024 * 1024  # larger ones go as a document
TYPES = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".txt": "text/plain",
         ".doc": "application/msword", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         ".xls": "application/vnd.ms-excel", ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
COMING = "The file is on its way"
UNSURE = "It is not known whether this went. Look at the office phone before sending it again."
RANK = {"wait": 0, "going": 0, "failed": 1, "sent": 1, "delivered": 2, "read": 3}


def number(phone: str) -> str:
    return f"+91 {phone[2:7]} {phone[7:]}" if phone.startswith("91") and len(phone) == 12 else f"+{phone}"


# ---- the conversation ---------------------------------------------------------------------------------------------------
def of(db: Session, firm_id: int, phone: str) -> ChatGroup | None:
    return db.scalar(select(ChatGroup).where(ChatGroup.firm_id == firm_id, ChatGroup.wa_phone == phone))


def lock(db: Session, firm_id: int, phone: str) -> None:
    """One at a time for a number: WhatsApp may tell of two messages at the same moment."""
    db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"wa:{firm_id}:{phone}"))))


def start(db: Session, firm_id: int, phone: str, name: str | None) -> ChatGroup:
    g = of(db, firm_id, phone)
    if g is None:
        g = ChatGroup(firm_id=firm_id, wa_phone=phone, name=(name or number(phone))[:80])
        db.add(g)
        db.flush()
        settle(db, g)
    return g


def staff(db: Session, g: ChatGroup) -> set[int]:
    if g.client_id:
        return with_access(db, db.get(Client, g.client_id))
    return set(db.scalars(select(User.id).where(User.firm_id == g.firm_id, User.is_active, User.role == "firm_admin")))


def let_in(db: Session, g: ChatGroup, ids: set[int]) -> None:
    """These staff have it from now on: what is there already doesn't count as unread."""
    have = set(db.scalars(select(ChatMember.user_id).where(ChatMember.group_id == g.id)))
    last = chat.last_id(db, g)
    for i in ids - have:
        db.add(ChatMember(firm_id=g.firm_id, client_id=g.client_id, group_id=g.id, user_id=i, read_id=last, delivered_id=last))
    db.flush()


def link(db: Session, g: ChatGroup, client_id: int) -> None:
    """The conversation is with this client: its staff have it, and nobody else."""
    g.client_id, g.wa_off = client_id, False
    db.flush()
    for t in (ChatMember, ChatMessage, ChatFile):
        db.execute(update(t).where(t.group_id == g.id).values(client_id=client_id).execution_options(synchronize_session=False))
    who = db.scalar(select(ClientContact.name).where(ClientContact.client_id == client_id, ClientContact.mobile == g.wa_phone).order_by(ClientContact.id))
    g.name = (who or g.name)[:80]
    let_in(db, g, staff(db, g))


def settle(db: Session, g: ChatGroup) -> None:
    """Finds whose number it is, when it is a saved contact of one client only."""
    if g.client_id is None:
        ids = inbound.owners(db, g.firm_id, g.wa_phone, "whatsapp")
        if len(ids) == 1:
            link(db, g, ids[0])


def contact_saved(db: Session, k: ClientContact) -> None:
    g = of(db, k.firm_id, k.mobile) if k.mobile else None
    if g:
        settle(db, g)


def filed(db: Session, g: ChatGroup) -> list[str]:
    """Files of this conversation that are in the client's folder too are kept once, and say so. Returns what to remove."""
    db.flush()
    gone = []
    for f in db.scalars(select(ChatFile).where(ChatFile.group_id == g.id)):
        d = db.scalar(select(PortalDoc).where(PortalDoc.client_id == (g.client_id or 0), PortalDoc.sha256 == f.sha256, PortalDoc.folder_id.isnot(None),
                                              PortalDoc.cleared_at.is_(None)).limit(1))
        if d and "folder" not in (f.saved_to or []):
            gone.append(f.storage_key)
            f.storage_key, f.saved_to = storage.again(d.storage_key), [*(f.saved_to or []), "folder"]
    return gone


def open_until(g: ChatGroup):
    until = g.wa_last_in + DAY if g.wa_last_in else None
    return until if until and until > utcnow() else None


# ---- what they write ----------------------------------------------------------------------------------------------------
def came(db: Session, a: WaAccount, m: dict) -> ChatMessage | None:
    """Keeps one message of theirs. None when it is here already, or the number was marked as not a client."""
    lock(db, a.firm_id, m["phone"])
    if db.scalar(select(ChatMessage.id).where(ChatMessage.firm_id == a.firm_id, ChatMessage.wa_id == m["message_id"])):
        return None
    g = start(db, a.firm_id, m["phone"], m["name"])
    settle(db, g)
    if g.wa_off:
        return None
    let_in(db, g, staff(db, g))
    to = db.scalar(select(ChatMessage.id).where(ChatMessage.group_id == g.id, ChatMessage.wa_id == m["reply_to"])) if m["reply_to"] else None
    msg = ChatMessage(firm_id=a.firm_id, client_id=g.client_id, group_id=g.id, body=m["text"] or m["caption"] or "", reply_to_id=to, wa_status="in",
                      wa_id=m["message_id"], wa_note=COMING if m["kind"] in ("image", "document") else m["note"])
    g.wa_last_in = utcnow()
    db.add(msg)
    db.flush()
    return msg


def file_came(db: Session, w: WaMessage, good: tuple[str, bytes] | None, why: str | None, in_folder: bool) -> None:
    m = db.get(ChatMessage, w.chat_message_id) if w.chat_message_id else None
    if m is None:
        return
    m.wa_note = why[:300] if why else None
    if good:
        chat.attach(db, m, [{**chat.keep(db, m.firm_id, *good), "saved_to": ["folder"] if in_folder else None}])
    db.flush()


def said_by_app(db: Session, firm_id: int, phone: str, body: str, ids: dict, error: str | None) -> None:
    g = of(db, firm_id, phone)
    if g and not g.wa_off:
        db.add(ChatMessage(firm_id=firm_id, client_id=g.client_id, group_id=g.id, body=body, wa_status="failed" if error else "sent", wa_at=utcnow(),
                           wa_id=ids.get("id"), wa_req=ids.get("req"), wa_note=error))


# ---- how far ours got ---------------------------------------------------------------------------------------------------
def heard(db: Session, a: WaAccount, d: dict) -> bool:
    """MSG91 telling that one of ours was sent, delivered, read or failed. d: its call with plain names."""
    now = str(d.get("eventname") or d.get("status") or "").lower()
    ids = [str(v)[:200] for k in ("uuid", "messageuuid", "requestid") if (v := d.get(k))]
    if now not in ("sent", "delivered", "read", "failed") or not ids:
        return False
    m = db.scalar(select(ChatMessage).where(ChatMessage.firm_id == a.firm_id, ChatMessage.wa_status.isnot(None), ChatMessage.wa_status != "in",
                                            or_(ChatMessage.wa_id.in_(ids), ChatMessage.wa_req.in_(ids))).with_for_update().limit(1))
    if m is None:
        return False
    if d.get("uuid"):
        m.wa_id = str(d["uuid"])[:200]
    if now == "failed":
        if RANK[m.wa_status] <= 1:
            m.wa_status, m.wa_note = "failed", (f"WhatsApp did not deliver this: {d['reason']}" if d.get("reason") else "WhatsApp did not deliver this")[:300]
    elif RANK[now] > RANK[m.wa_status] or m.wa_status == "failed":
        m.wa_status, m.wa_note = now, None
    return True


# ---- sending ------------------------------------------------------------------------------------------------------------
def signed(name: str, body: str, quoted: str | None = None) -> str:
    """As the person reads it: who writes, what it answers, and the words."""
    return "\n".join(x for x in (f"*{name.replace('*', '')}*", f"> {quoted}" if quoted else "", body) if x)


def file_link(f: ChatFile) -> str:
    token = encrypt(f"wa:{f.firm_id}:{f.id}:{int(time.time()) + LINK_FOR}")
    return f"{get_settings().public_api_url.rstrip('/')}{FILE_LINK}/{token}/{quote(f.filename)}"


def linked_file(token: str) -> tuple[str, bytes, str] | None:
    """The file behind a link of ours, while it is open."""
    try:
        what, firm, i, until = decrypt(token).split(":")
        if what != "wa" or int(until) < time.time():
            return None
        with db_session(int(firm)) as db:
            f = db.get(ChatFile, int(i))
            return (f.filename, files.load(f.storage_key), TYPES.get(PurePath(f.filename).suffix.lower(), "application/octet-stream")) if f else None
    except ValueError:
        return None


def _payload(db: Session, a: WaAccount, g: ChatGroup, m: ChatMessage) -> tuple[str, dict]:
    if m.wa_template:
        t = m.wa_template
        return SEND + "bulk/", {"integrated_number": a.number, "content_type": "template", "payload": {
            "messaging_product": "whatsapp", "type": "template", "template": {
                "name": t["name"], "language": {"code": "en", "policy": "deterministic"}, "namespace": t.get("namespace"),
                "to_and_components": [{"to": [g.wa_phone], "components": {f"body_{n}": {"type": "text", "value": v} for n, v in enumerate(t["values"], 1)}}]}}}
    q = db.get(ChatMessage, m.reply_to_id) if m.reply_to_id else None
    text = signed(db.get(User, m.user_id).name, m.body, (chat.short(q, 120) or "File") if q else None)
    to = {"integrated_number": a.number, "recipient_number": g.wa_phone}
    f = db.scalar(select(ChatFile).where(ChatFile.message_id == m.id).order_by(ChatFile.id).limit(1))
    if f is None:
        return SEND, {**to, "content_type": "text", "text": text}
    photo = TYPES.get(PurePath(f.filename).suffix.lower(), "").startswith("image/") and f.size <= PHOTO
    return SEND, {**to, "content_type": "image" if photo else "document", "attachment_url": file_link(f), "caption": text,
                  **({} if photo else {"filename": f.filename})}


def post(url: str, authkey: str, body: dict) -> tuple[dict, str | None]:
    """Hands one message to MSG91. Its numbers for it, and why it was not taken."""
    try:
        r = httpx.post(url, json=body, headers={"authkey": authkey, "accept": "application/json"}, timeout=30)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return {}, "MSG91 could not be reached. Try again in a few minutes."
    except httpx.HTTPError:
        return {}, UNSURE
    try:
        out = r.json()
    except ValueError:
        out = {}
    out = out if isinstance(out, dict) else {}
    data = out.get("data") if isinstance(out.get("data"), dict) else {}
    if r.status_code >= 400 or out.get("hasError") or str(out.get("status") or out.get("type") or "").lower() in ("fail", "error"):
        why = out.get("errors") or out.get("message") or data.get("message") or out.get("data") or r.status_code
        return {}, f"MSG91 did not take it: {why}"[:300]
    pick = lambda *ks: next((str(v)[:200] for k in ks for v in (out.get(k), data.get(k)) if isinstance(v, str) and v), None)  # noqa: E731
    return {"id": pick("message_uuid", "uuid"), "req": pick("request_id", "requestId")}, None


def deliver(firm_id: int, ids: list[int]) -> None:
    """Sends these in turn. Each is claimed first, so that none goes twice."""
    for i in ids:
        try:
            with db_session(firm_id) as db:
                m = db.scalar(select(ChatMessage).where(ChatMessage.id == i, ChatMessage.wa_status == "wait").with_for_update())
                a = db.scalar(select(WaAccount).where(WaAccount.firm_id == firm_id))
                if m is None:
                    continue
                if a is None:
                    m.wa_status, m.wa_note = "failed", "WhatsApp is not connected any more"
                    continue
                url, body = _payload(db, a, db.get(ChatGroup, m.group_id), m)
                authkey, m.wa_status, m.wa_at = decrypt(a.authkey_enc), "going", utcnow()
            got, error = post(url, authkey, body)
            with db_session(firm_id) as db:
                m = db.scalar(select(ChatMessage).where(ChatMessage.id == i).with_for_update())
                m.wa_id, m.wa_req = got.get("id") or m.wa_id, got.get("req")
                if m.wa_status == "going":
                    m.wa_status, m.wa_note = ("failed", error) if error else ("sent", None)
        except Exception:
            log.exception("WhatsApp message %s could not be sent", i)


def sweep(firm_id: int) -> None:
    """One left half way, as when the server restarted, is not sent again by itself."""
    with db_session(firm_id) as db:
        db.execute(update(ChatMessage).where(ChatMessage.firm_id == firm_id, ChatMessage.wa_status.in_(("wait", "going")), ChatMessage.wa_at < utcnow() - LATE)
                   .values(wa_status="failed", wa_note=UNSURE).execution_options(synchronize_session=False))


def waiting(db: Session, g: ChatGroup) -> list[InboundItem]:
    """Files this number sent that wait for someone to say whose they are."""
    return list(db.scalars(select(InboundItem).where(InboundItem.firm_id == g.firm_id, InboundItem.via == "whatsapp", InboundItem.sender == g.wa_phone,
                                                     InboundItem.status == "waiting").order_by(InboundItem.id).with_for_update()))
