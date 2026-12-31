"""WhatsApp through MSG91: understands its calls, fetches the files that come, and tells the sender how many came. The
conversations themselves are app.portal.wachat."""

import hashlib
import ipaddress
import json
import logging
import re
import socket
from datetime import timedelta
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

import httpx
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import decrypt
from app.core.db import db_session, engine
from app.models import WaAccount, WaMessage, utcnow
from app.portal import files, folders, inbound, wachat

log = logging.getLogger(__name__)
SEND = "https://control.msg91.com/api/v5/whatsapp/whatsapp-outbound-message/"
QUIET = timedelta(seconds=40)  # photos sent together arrive one by one; they are taken once no more come
TRIES = 5
AT_ONCE, AT_ONCE_BYTES = 20, 60 * 1024 * 1024
LOCK = 7_440_000


# ---- what MSG91 tells us ------------------------------------------------------------------------------------------------
def _loose(v):
    """MSG91 sends some lists and objects as text inside the JSON."""
    if isinstance(v, str) and v[:1] in "[{":
        try:
            return json.loads(v)
        except ValueError:
            pass
    return v


WORDS = ("text", "caption")  # what a person wrote is never taken apart, even when it looks like JSON


def _flat(d: dict) -> dict:
    """customerNumber and customer_number are the same field."""
    names = ((re.sub(r"[^a-z]", "", str(k).lower()), v) for k, v in d.items())
    return {k: v if k in WORDS else _loose(v) for k, v in names}


OTHER = {"audio": "Voice message", "voice": "Voice message", "video": "Video", "sticker": "Sticker", "location": "Location", "contacts": "Contact card",
         "contact": "Contact card", "order": "Order"}
FILES = ("image", "document")


def _call(body) -> dict | None:
    body = _loose(body)
    if isinstance(body, list):
        body = body[0] if body else None
    return _flat(body) if isinstance(body, dict) else None


def said(body) -> dict | None:
    """One message a person wrote, or None when it is anything else: a delivery report, our own message, a reaction."""
    d = _call(body)
    if d is None or str(d.get("direction") or "inbound").lower() not in ("inbound", "0") or d.get("templatename"):
        return None
    m = d.get("messages")
    m = m[0] if isinstance(m, list) and m else m
    m = m if isinstance(m, dict) else {}
    kind = str(m.get("type") or d.get("contenttype") or d.get("messagetype") or "").lower()
    kind = {"photo": "image", "file": "document"}.get(kind, kind)
    part = m.get(kind) if isinstance(m.get(kind), dict) else {}
    phone = re.sub(r"\D", "", str(d.get("customernumber") or m.get("from") or ""))
    mid = str(m.get("id") or d.get("uuid") or d.get("messageuuid") or d.get("requestid") or "")
    if not 8 <= len(phone) <= 15 or not mid:
        return None

    def first(*v) -> str | None:
        return next((x.replace("\x00", "").strip() for x in v if isinstance(x, str) and x.strip()), None)

    def inner(*keys) -> str | None:
        """The button they pressed, wherever it is told."""
        for v in (part, _loose(d.get(kind))):
            v = v if isinstance(v, dict) else {}
            for x in (v, v.get("button_reply"), v.get("list_reply")):
                if isinstance(x, dict) and (t := first(*(x.get(k) for k in keys))):
                    return t
        return None

    text = note = None
    if kind in ("text", "button", "interactive"):
        text = first(part.get("body"), d.get("text"), inner("text", "title"))
        if text is None:
            return None
    elif kind in OTHER:
        note = f"{OTHER[kind]}. Open it on the office phone."
    elif kind not in FILES:
        return None
    context = m.get("context") if isinstance(m.get("context"), dict) else {}
    return {"message_id": mid[:200], "phone": phone, "kind": kind, "name": (first(d.get("customername")) or "")[:200] or None,
            "url": first(d.get("url"), part.get("url"), part.get("link")), "filename": (first(d.get("filename"), part.get("filename")) or "")[-300:] or None,
            "caption": (first(d.get("caption"), part.get("caption")) or "")[:4000] or None, "text": (text or "")[:8000] or None, "note": note,
            "reply_to": first(d.get("replymsgid"), context.get("id"))}


def read(body) -> dict | None:
    """The one file in a call, if there is one."""
    m = said(body)
    return m if m and m["kind"] in FILES else None


def note(db: Session, a: WaAccount, body) -> bool:
    """What came, into the conversation with that number. A file is fetched later."""
    a.seen_at = utcnow()
    d = _call(body)
    if d and wachat.heard(db, a, d):
        return True
    m = said(body)
    if m is None or db.scalar(select(WaMessage.id).where(WaMessage.firm_id == a.firm_id, WaMessage.message_id == m["message_id"])):
        return False
    msg = wachat.came(db, a, m)
    if m["kind"] not in FILES:
        return msg is not None
    db.add(WaMessage(firm_id=a.firm_id, chat_message_id=msg.id if msg else None, caption=(m["caption"] or "")[:600] or None,
                     **{k: m[k] for k in ("message_id", "phone", "name", "kind", "url", "filename")}))
    db.flush()
    return True


# ---- fetching -----------------------------------------------------------------------------------------------------------
class NotFetched(Exception):
    pass


def _public(url: str) -> None:
    u = urlsplit(url)
    if u.scheme != "https" or not u.hostname or u.port not in (None, 443):
        raise NotFetched("its address is not one that can be opened")
    try:
        found = {x[4][0] for x in socket.getaddrinfo(u.hostname, 443, type=socket.SOCK_STREAM)}
    except OSError as e:
        raise NotFetched("WhatsApp's file server did not answer") from e
    if not all(ipaddress.ip_address(a.split("%")[0]).is_global for a in found):
        raise NotFetched("its address is not one that can be opened")


def fetch(url: str | None, authkey: str) -> bytes:
    limit = get_settings().max_upload_mb * 1024 * 1024
    if not url:
        raise NotFetched("no file came with the message")
    try:
        with httpx.Client(timeout=30) as c:
            for _ in range(4):
                _public(url)
                host = urlsplit(url).hostname or ""
                mine = host == "msg91.com" or host.endswith(".msg91.com")  # the key goes to nobody else
                with c.stream("GET", url, headers={"authkey": authkey} if mine else {}) as r:
                    if r.is_redirect:
                        url = urljoin(url, r.headers.get("location", ""))
                        continue
                    if r.status_code != 200:
                        raise NotFetched(f"WhatsApp's file server answered {r.status_code}")
                    out = b""
                    for part in r.iter_bytes():
                        out += part
                        if len(out) > limit:
                            return out  # files.check says it is too large
                    return out
    except (httpx.HTTPError, httpx.InvalidURL) as e:
        raise NotFetched("WhatsApp's file server did not answer") from e
    raise NotFetched("WhatsApp's file server did not answer")


def _name(m: WaMessage, n: int, data: bytes) -> str:
    if m.filename:
        return m.filename
    end = "pdf" if data[:5] == b"%PDF-" else "png" if data[:4] == b"\x89PNG" else "jpg"
    return f"WhatsApp {m.created_at.astimezone(ZoneInfo('Asia/Kolkata')):%d %b %Y %H.%M} ({n}).{end}"


# ---- filing -------------------------------------------------------------------------------------------------------------
def take_all() -> None:
    with db_session(platform_admin=True) as db:
        firms = list(db.scalars(select(WaMessage.firm_id).where(WaMessage.status == "new").distinct()))
        connected = list(db.scalars(select(WaAccount.firm_id)))
    for f in connected:
        wachat.sweep(f)
    for f in firms:
        try:
            take(f)
        except Exception:
            log.exception("WhatsApp files of firm %s could not be taken", f)


def take(firm_id: int) -> int:
    """Files what each person sent, once they have stopped sending. Returns how many batches."""
    with engine().connect() as lock:
        if not lock.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK + firm_id}):
            return 0
        try:
            with db_session(firm_id) as db:
                a = db.scalar(select(WaAccount).where(WaAccount.firm_id == firm_id))
                if a is None:
                    return 0
                if folders.full():
                    a.error = "The server's storage is nearly full. Clear received files first; what clients sent is taken after that."
                    return 0
                number, authkey, reply = a.number, decrypt(a.authkey_enc), a.reply
                ready = list(db.scalars(select(WaMessage.phone).where(WaMessage.status == "new").group_by(WaMessage.phone)
                                        .having(func.max(WaMessage.created_at) < utcnow() - QUIET)))
            return sum(_batch(firm_id, p, number, authkey, reply) for p in ready)
        finally:
            lock.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK + firm_id})


def _batch(firm_id: int, phone: str, number: str, authkey: str, reply: bool) -> bool:
    with db_session(firm_id) as db:
        rows = list(db.scalars(select(WaMessage).where(WaMessage.status == "new", WaMessage.phone == phone).order_by(WaMessage.id).limit(AT_ONCE)))
        out = inbound.Message(digest="", via="whatsapp", sender=phone, sender_name=next((m.name for m in rows if m.name), ""),
                              text=" / ".join(dict.fromkeys(m.caption for m in rows if m.caption))[:600])
        used, size, waits, each = [], 0, False, {}  # each: the file of a message, or why there is none
        for n, m in enumerate(rows, 1):
            try:
                data = fetch(m.url, authkey)
            except NotFetched as e:
                m.tries += 1
                waits = waits or m.tries < TRIES
                used.append(m)
                out.problems.append({"filename": m.filename or f"Photo {n}", "why": f"{e}. Open it on the office phone."})
                each[m.id] = (None, f"This file could not be fetched: {e}. Open it on the office phone.")
                continue
            used.append(m)
            size += len(data)
            name = _name(m, n, data)
            try:
                out.good.append(files.check(name, data))
                each[m.id] = (out.good[-1], None)
            except HTTPException as e:
                out.problems.append({"filename": name[-200:], "why": str(e.detail)})
                each[m.id] = (None, f"{e.detail} Open it on the office phone.")
            if size > AT_ONCE_BYTES:
                break
        if waits:  # tried again with the next round, all together
            return False
        out.digest = hashlib.sha256("\n".join(m.message_id for m in used).encode()).hexdigest()
        it = inbound.take(db, firm_id, out)
        db.flush()
        for m in used:
            m.status, m.item_id, m.url = "done", it.id, None
            wachat.file_came(db, m, *each[m.id], in_folder=it.status == "filed")
        known = bool(inbound.owners(db, firm_id, phone, "whatsapp"))
        got, bad = len(out.good), len(out.problems)
    if reply and known:
        _tell(firm_id, number, phone, authkey, got, bad)
    return True


def _tell(firm_id: int, number: str, phone: str, authkey: str, got: int, bad: int) -> None:
    s = f"Thank you. We received {got} file{'' if got == 1 else 's'}." if got else ""
    if bad:
        s = f"{s} {bad} file{'' if bad == 1 else 's'} could not be opened. Please send {'it' if bad == 1 else 'them'} again as a PDF or photo.".strip()
    ids: dict = {}
    error = send(number, phone, authkey, s, ids)
    with db_session(firm_id) as db:
        a = db.scalar(select(WaAccount).where(WaAccount.firm_id == firm_id))
        if a:
            a.error = error
        wachat.said_by_app(db, firm_id, phone, s, ids, error)


def send(number: str, phone: str, authkey: str, message: str, ids: dict | None = None) -> str | None:
    """A plain message, allowed within 24 hours of theirs. Returns why it failed, if it did. ids takes MSG91's numbers for it."""
    try:
        r = httpx.post(SEND, params={"integrated_number": number, "recipient_number": phone, "content_type": "text", "text": message},
                       headers={"authkey": authkey, "accept": "application/json", "content-type": "application/json"}, timeout=20)
        body = r.json() if "json" in r.headers.get("content-type", "") else {}
    except (httpx.HTTPError, ValueError):
        return "The files came, but the reply could not be sent: MSG91 did not answer."
    failed = r.status_code >= 400 or (isinstance(body, dict) and (body.get("hasError") or str(body.get("type") or body.get("status")).lower() in ("error", "fail")))
    if not failed:
        data = body.get("data") if isinstance(body, dict) and isinstance(body.get("data"), dict) else {}
        if ids is not None and isinstance(body, dict):
            ids.update(id=data.get("message_uuid") or body.get("message_uuid"), req=body.get("request_id") or data.get("request_id"))
        return None
    why = body.get("message") or body.get("errors") if isinstance(body, dict) else ""
    return f"The files came, but MSG91 did not send the reply: {why or r.status_code}"[:300]
