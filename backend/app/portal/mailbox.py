"""Reads the firm's mailbox for bills over IMAP. The mailbox itself is never changed."""

import imaplib
import ipaddress
import logging
import re
import socket
import ssl
from contextlib import contextmanager
from datetime import timedelta

from sqlalchemy import select, text

from app.core.crypto import decrypt
from app.core.db import db_session, engine
from app.models import InboundItem, Mailbox, utcnow
from app.portal import folders, inbound

log = logging.getLogger(__name__)
PORT, TIMEOUT = 993, 30
AT_ONCE = 25  # emails in one check; the rest come with the next
MAX_MAIL = 60 * 1024 * 1024
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")  # as IMAP writes them, in any language
LOCK = 7_430_000  # with the mailbox's id: one check of a mailbox at a time


class MailError(Exception):
    """Said to the person as it is."""


def _public(host: str) -> None:
    """Only a mail server on the internet, never something beside this server."""
    try:
        found = {x[4][0] for x in socket.getaddrinfo(host, PORT, type=socket.SOCK_STREAM)}
    except OSError as e:
        raise MailError(f"There is no mail server named {host}. Check the name.") from e
    if not all(ipaddress.ip_address(a.split("%")[0]).is_global for a in found):
        raise MailError(f"{host} is not a mail server on the internet")


@contextmanager
def open_box(host: str, username: str, password: str):
    _public(host)
    try:
        im = imaplib.IMAP4_SSL(host, PORT, ssl_context=ssl.create_default_context(), timeout=TIMEOUT)
    except ssl.SSLCertVerificationError as e:
        raise MailError(f"{host} answered, but its security certificate is for another name. Ask your email provider for the right incoming mail server name.") from e
    except (OSError, imaplib.IMAP4.error) as e:
        raise MailError(f"{host} did not answer. Check the mail server name, or try again in a few minutes.") from e
    try:
        try:
            im.login(username, password)
        except imaplib.IMAP4.error as e:
            raise MailError("The mail server did not accept this email address and password. Type the password again. "
                            "Zoho Mail and Google need an app password made for this, not the usual one.") from e
        except UnicodeEncodeError as e:
            raise MailError("The password has a character the mail server can't take. Set one with English letters, numbers and symbols.") from e
        ok, _ = im.select("INBOX", readonly=True)
        if ok != "OK":
            raise MailError("The mailbox has no Inbox that can be read")
        yield im
    except (OSError, imaplib.IMAP4.error) as e:
        raise MailError("The connection to the mail server broke. It is tried again at the next check.") from e
    finally:
        try:
            im.logout()
        except (OSError, imaplib.IMAP4.error):
            pass


def _number(im, code: str) -> int:
    _, v = im.response(code)
    return int(v[0]) if v and v[0] else 0


def start(host: str, username: str, password: str) -> dict:
    """Tries the sign-in. Only emails that come after this are read."""
    with open_box(host, username, password) as im:
        uids = _uids(im, "ALL")
        return {"uid_validity": _number(im, "UIDVALIDITY"), "last_uid": max(uids, default=0)}


def _uids(im, *what: str) -> list[int]:
    ok, got = im.uid("SEARCH", None, *what)
    if ok != "OK":
        raise MailError("The mail server could not list the emails")
    return sorted(int(x) for x in (got[0] or b"").split())


def _size(im, uid: int) -> int:
    _, got = im.uid("FETCH", str(uid), "(RFC822.SIZE)")
    found = re.search(rb"RFC822\.SIZE (\d+)", b" ".join(x if isinstance(x, bytes) else x[0] for x in got or [] if x))
    return int(found[1]) if found else 0


def _raw(im, uid: int, part: str = "BODY.PEEK[]") -> bytes | None:
    ok, got = im.uid("FETCH", str(uid), f"({part})")
    return next((x[1] for x in got or [] if isinstance(x, tuple)), None) if ok == "OK" else None


def check(firm_id: int) -> dict:
    """Reads what is new. Each email is saved on its own, so one that fails doesn't hold up the rest."""
    with db_session(firm_id) as db:
        box = db.scalar(select(Mailbox).where(Mailbox.firm_id == firm_id))
        if box is None:
            return {"read": 0, "busy": False}
        bid, host, user = box.id, box.host, box.username
        validity, last, since = box.uid_validity, box.last_uid, box.checked_at or box.created_at
        try:
            password = decrypt(box.password_enc)
        except ValueError:
            box.error = "The saved password can't be opened. Connect the mailbox again."
            return {"read": 0, "busy": False, "error": box.error}
    with engine().connect() as lock:
        if not lock.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK + bid}):
            return {"read": 0, "busy": True}
        try:
            return _read(firm_id, bid, host, user, password, validity, last, since)
        finally:
            lock.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK + bid})


def _read(firm_id: int, bid: int, host: str, user: str, password: str, validity: int | None, last: int, since) -> dict:
    n, error, more = 0, None, False
    try:
        with open_box(host, user, password) as im:
            now = _number(im, "UIDVALIDITY")
            if now != validity:  # the server numbered its emails afresh; those already taken are known by their content
                day = since - timedelta(days=1)
                recent = _uids(im, "SINCE", f"{day.day:02d}-{MONTHS[day.month - 1]}-{day.year}")
                last = recent[0] - 1 if recent else max(_uids(im, "ALL"), default=0)
                with db_session(firm_id) as db:
                    b = db.get(Mailbox, bid)
                    b.uid_validity, b.last_uid = now, last
            uids = [u for u in _uids(im, "UID", f"{last + 1}:*") if u > last]  # "*" gives the last one even when it is older
            more = len(uids) > AT_ONCE
            for uid in uids[:AT_ONCE]:
                if folders.full():
                    raise MailError("The server's storage is nearly full. Clear received files first; the emails wait in the mailbox.")
                n += _one(firm_id, im, uid)
                with db_session(firm_id) as db:
                    db.get(Mailbox, bid).last_uid = uid
    except MailError as e:
        error = str(e)
    with db_session(firm_id) as db:
        box = db.get(Mailbox, bid)
        if box:
            box.error = error and error[:300]
            if error is None:
                box.checked_at = utcnow()
    return {"read": n, "busy": False, "more": more, **({"error": error} if error else {})}


def _one(firm_id: int, im, uid: int) -> int:
    big = _size(im, uid) > MAX_MAIL
    raw = _raw(im, uid, "BODY.PEEK[HEADER]" if big else "BODY.PEEK[]")
    if raw is None:  # deleted meanwhile
        return 0
    m = inbound.parse(raw)
    if big:
        m.problems.append({"filename": "The whole email", "why": f"larger than {MAX_MAIL // 1024 // 1024} MB. Open it in the mailbox."})
    with db_session(firm_id) as db:
        if db.scalar(select(InboundItem.id).where(InboundItem.digest == m.digest)):
            return 0
    try:
        with db_session(firm_id) as db:
            inbound.take(db, firm_id, m)
    except Exception as e:  # shown to the firm, who can still open it in the mailbox
        log.exception("An email could not be filed")
        why = str(getattr(e, "detail", "")) or "it could not be read. Open it in the mailbox."
        with db_session(firm_id) as db:
            db.add(InboundItem(firm_id=firm_id, digest=m.digest, sender=m.sender or "unknown", sender_name=m.sender_name or None, subject=m.subject or None,
                               status="empty", problems=[{"filename": "The whole email", "why": why}]))
    return 1


def check_all() -> None:
    with db_session(platform_admin=True) as db:
        firms = list(db.scalars(select(Mailbox.firm_id)))
    for f in firms:
        try:
            check(f)
        except Exception:
            log.exception("The mailbox of firm %s could not be checked", f)
