"""What clients send without signing in: whose it is, and into which folder it goes."""

import hashlib
import re
from dataclasses import dataclass, field
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.models import (
    AuditEvent, Client, ClientContact, InboundFile, InboundItem, Mailbox, PortalAccess, PortalDoc, PortalFolder, PortalRequest, PortalUser, User,
)
from app.portal import files, folders, view

FOLDER = {"email": "Bills by email", "whatsapp": "Bills by WhatsApp"}
LOGO = 40 * 1024  # a smaller picture inside the text is a signature or logo, not a bill
MAX_PARTS = 100


@dataclass
class Message:
    digest: str
    sender: str = ""
    sender_name: str = ""
    subject: str = ""
    text: str = ""
    via: str = "email"
    unsure: bool = False  # the sender's own mail server says the address may be made up
    good: list[tuple[str, bytes]] = field(default_factory=list)
    problems: list[dict] = field(default_factory=list)


def _header(m: EmailMessage, name: str) -> str:
    try:
        return re.sub(r"[\x00-\x1f\x7f]+", " ", str(m.get(name) or "")).strip()
    except Exception:  # a header that can't be read is as good as none
        return ""


def _made_up(m: EmailMessage) -> bool:
    said = " ".join(str(x) for x in m.get_all("Authentication-Results") or []).lower()
    return "dmarc=fail" in said or (bool(re.search(r"\bspf=(soft)?fail", said)) and "dkim=pass" not in said)


def _text(m: EmailMessage) -> str:
    try:
        body = m.get_body(("plain", "html"))
        s = body.get_content() if body else ""
    except Exception:
        return ""
    if body.get_content_subtype() == "html":
        s = re.sub(r"(?is)<(script|style|head).*?</\1>|<[^>]+>|&nbsp;", " ", s)
    return re.sub(r"\s+", " ", s.replace("\x00", "")).strip()[:600]


def parse(raw: bytes) -> Message:
    m = BytesParser(policy=policy.default).parsebytes(raw)
    out = Message(digest=hashlib.sha256(raw).hexdigest(), subject=_header(m, "Subject")[:300], text=_text(m))
    try:
        who = [a for h in m.get_all("From") or [] for a in h.addresses]
    except Exception:
        who = []
    if who:
        out.sender, out.sender_name = who[0].addr_spec.lower().replace("\x00", "")[:254], who[0].display_name.replace("\x00", "")[:200]
    out.unsure = len(who) != 1 or _made_up(m)
    n = 0
    for p in m.walk():
        if p.is_multipart():
            continue
        name = p.get_filename()
        picture = p.get_content_maintype() == "image"
        if not name and not picture:
            continue
        n += 1
        if n > MAX_PARTS:
            out.problems.append({"filename": "The rest", "why": f"more than {MAX_PARTS} files in one email"})
            break
        try:
            data = p.get_payload(decode=True) or b""
        except Exception:
            data = b""
        if picture and len(data) < LOGO and (p.get("Content-ID") or p.get_content_disposition() == "inline"):
            continue
        name = name or f"Photo {n}.{p.get_content_subtype().replace('jpeg', 'jpg')}"
        try:
            out.good.append(files.check(name, data))
        except HTTPException as e:
            out.problems.append({"filename": name[-200:], "why": str(e.detail)})
    return out


def owners(db: Session, firm_id: int, email: str, via: str = "email") -> list[int]:
    """The clients this address or number writes for: a saved contact, or someone with a client login."""
    if not email:
        return []
    if via == "whatsapp":
        return sorted(set(db.scalars(select(ClientContact.client_id).where(ClientContact.firm_id == firm_id, ClientContact.mobile == email))))
    ids = set(db.scalars(select(ClientContact.client_id).where(ClientContact.firm_id == firm_id, ClientContact.email == email)))
    ids |= set(db.scalars(select(PortalAccess.client_id).join(PortalUser, PortalUser.id == PortalAccess.portal_user_id)
                          .where(PortalUser.firm_id == firm_id, func.lower(PortalUser.email) == email, PortalUser.is_active)))
    return sorted(ids)


def is_team(db: Session, firm_id: int, email: str) -> bool:
    """Someone of the firm, who forwards for a client. Which client is never fixed."""
    box = db.scalar(select(Mailbox.address).where(Mailbox.firm_id == firm_id))
    return bool(box and email == box.lower()) or db.scalar(select(User.id).where(User.firm_id == firm_id, func.lower(User.email) == email)) is not None


def take(db: Session, firm_id: int, m: Message) -> InboundItem:
    """Files one message, or leaves it waiting for a person."""
    who = owners(db, firm_id, m.sender, m.via)
    reason = "unsure" if m.unsure else "team" if is_team(db, firm_id, m.sender) else "unknown" if not who else "several" if len(who) > 1 else None
    it = InboundItem(firm_id=firm_id, via=m.via, digest=m.digest, sender=m.sender or "unknown", sender_name=m.sender_name or None, subject=m.subject or None,
                     text=m.text or None, problems=m.problems or None, status="empty")
    if not m.good:  # nothing to file, but what was sent and couldn't be taken still shows
        it.client_id = who[0] if reason is None else None
        db.add(it)
    elif reason:
        it.status, it.reason, it.options = "waiting", reason, who or None
        db.add(it)
        db.flush()
        for name, data in m.good:
            db.add(InboundFile(firm_id=firm_id, item_id=it.id, **files.save(firm_id, name, data)))
    else:
        db.add(it)
        db.flush()
        put(db, it, db.get(Client, who[0]), m.good, None)
    db.flush()
    return it


def put(db: Session, it: InboundItem, c: Client, good: list[tuple[str, bytes]], by: User | None) -> None:
    """Into the client's folder for this month. Hidden from the client's staff at first, as an owner may mail salaries too."""
    month = folders.get_or_make(db, c, month_folder(db, c), FOLDER[it.via], private=True)

    def note(d: PortalDoc, r: PortalRequest | None) -> None:
        after = {"filename": d.filename, "sha256": d.sha256, "size": d.size, "from": it.sender}
        if by:
            audit(db, by, f"portal_doc.by_{it.via}", "portal_doc", d.id, client_id=c.id, after=after)
        else:
            db.add(AuditEvent(firm_id=c.firm_id, client_id=c.id, user_email=f"{it.via}: {it.sender}"[:254], action=f"portal_doc.by_{it.via}",
                              entity_type="portal_doc", entity_id=str(d.id), after=after))

    out = folders.put(db, month, good, note, via=it.via, sender=it.sender)
    it.client_id, it.status, it.reason, it.folder_id, it.added, it.same = c.id, "filed", None, month.id, out["added"], out["same"]
    it.done_by = by.id if by else None


def month_folder(db: Session, c: Client) -> PortalFolder:
    """This month's folder that everyone at the client sees, as uploads use."""
    name = folders.month_name(view.today().strftime("%Y-%m"))
    f = next((x for x in folders.all_of(db, c.id, "staff") if x.parent_id is None and x.name.lower() == name.lower()), None)
    return f or folders.get_or_make(db, c, None, name)


def held(db: Session, it: InboundItem) -> list[InboundFile]:
    return list(db.scalars(select(InboundFile).where(InboundFile.item_id == it.id).order_by(InboundFile.id)))


def assign(db: Session, it: InboundItem, c: Client, by: User) -> list[str]:
    """A waiting email goes to this client. Returns the stored copies to remove once this is saved."""
    fs = held(db, it)
    put(db, it, c, [(f.filename, files.load(f.storage_key)) for f in fs], by)
    for f in fs:
        db.delete(f)
    return [f.storage_key for f in fs]
