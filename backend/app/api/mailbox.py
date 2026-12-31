"""Clients' contacts, the firm's mailbox for bills, and the emails that wait for a person."""

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select

from app.core.audit import audit
from app.core.crypto import encrypt
from app.core.deps import Ctx, current_ctx, require_any, require_firm_admin, visible_client_ids
from app.models import Client, ClientContact, InboundFile, InboundItem, Mailbox, PortalAccess, PortalUser, utcnow
from app.portal import files, folders, inbound, mailbox, wachat

router = APIRouter(prefix="/api", tags=["mailbox"])


# ---- who writes for a client ------------------------------------------------------------------------------------------
class ContactIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr | None = None
    mobile: str | None = Field(None, max_length=30)


def mobile(v: str | None) -> str | None:
    """Digits with the country code. Ten digits are an Indian mobile."""
    if not (v or "").strip():
        return None
    digits = re.sub(r"\D", "", v).lstrip("0")
    abroad = v.strip().startswith(("+", "00"))
    if not abroad and re.fullmatch(r"(91)?[6-9]\d{9}", digits):
        return "91" + digits[-10:]
    if abroad and (re.fullmatch(r"91[6-9]\d{9}", digits) or (not digits.startswith("91") and 8 <= len(digits) <= 15)):
        return digits
    raise HTTPException(400, "Check the mobile number. Outside India, start with + and the country code.")


def _contact(k: ClientContact) -> dict:
    return {"id": k.id, "name": k.name, "email": k.email, "mobile": k.mobile}


def _values(ctx: Ctx, client_id: int, body: ContactIn, skip: int = 0) -> dict:
    v = {"name": body.name.strip(), "email": body.email.lower() if body.email else None, "mobile": mobile(body.mobile)}
    if not v["name"]:
        raise HTTPException(400, "Type the person's name")
    if not v["email"] and not v["mobile"]:
        raise HTTPException(400, "Type an email address or a mobile number")
    for col, what in ((ClientContact.email, "email address"), (ClientContact.mobile, "mobile number")):
        x = v[col.key]
        if x and ctx.db.scalar(select(ClientContact.id).where(ClientContact.client_id == client_id, col == x, ClientContact.id != skip)):
            raise HTTPException(409, f"This {what} is already saved for this client")
    if v["email"] and inbound.is_team(ctx.db, ctx.db.get(Client, client_id).firm_id, v["email"]):
        raise HTTPException(400, "This address is of your own team. What your team forwards always waits for you to choose the client.")
    return v


@router.get("/clients/{client_id}/contacts")
def contacts(client_id: int, ctx: Ctx = Depends(current_ctx)):
    """The saved people, and those with a client login, whose email address counts as well."""
    require_any(ctx, client_id, "view")
    rows = ctx.db.scalars(select(ClientContact).where(ClientContact.client_id == client_id).order_by(ClientContact.name, ClientContact.id))
    logins = ctx.db.scalars(select(PortalUser).join(PortalAccess, PortalAccess.portal_user_id == PortalUser.id)
                            .where(PortalAccess.client_id == client_id, PortalUser.is_active).order_by(PortalUser.name))
    box = ctx.db.scalar(select(Mailbox.address).where(Mailbox.firm_id == ctx.db.get(Client, client_id).firm_id))
    return {"contacts": [_contact(k) for k in rows], "logins": [{"name": u.name, "email": u.email} for u in logins], "mailbox": box}


@router.post("/clients/{client_id}/contacts")
def add_contact(client_id: int, body: ContactIn, ctx: Ctx = Depends(current_ctx)):
    require_any(ctx, client_id, "prepare")
    k = ClientContact(firm_id=ctx.db.get(Client, client_id).firm_id, client_id=client_id, created_by=ctx.user.id, **_values(ctx, client_id, body))
    ctx.db.add(k)
    ctx.db.flush()
    audit(ctx.db, ctx.user, "contact.add", "client_contact", k.id, client_id=client_id, after=_contact(k))
    wachat.contact_saved(ctx.db, k)
    return _contact(k)


def _mine(ctx: Ctx, contact_id: int) -> ClientContact:
    k = ctx.db.get(ClientContact, contact_id)
    if k is None:
        raise HTTPException(404, "Contact not found")
    require_any(ctx, k.client_id, "prepare")
    return k


@router.put("/contacts/{contact_id}")
def change_contact(contact_id: int, body: ContactIn, ctx: Ctx = Depends(current_ctx)):
    k = _mine(ctx, contact_id)
    before = _contact(k)
    for a, v in _values(ctx, k.client_id, body, k.id).items():
        setattr(k, a, v)
    ctx.db.flush()
    wachat.contact_saved(ctx.db, k)
    audit(ctx.db, ctx.user, "contact.change", "client_contact", k.id, client_id=k.client_id, before=before, after=_contact(k))
    return _contact(k)


@router.delete("/contacts/{contact_id}")
def delete_contact(contact_id: int, ctx: Ctx = Depends(current_ctx)):
    k = _mine(ctx, contact_id)
    audit(ctx.db, ctx.user, "contact.delete", "client_contact", k.id, client_id=k.client_id, before=_contact(k))
    ctx.db.delete(k)
    return {"ok": True}


# ---- the mailbox (firm admins only) -------------------------------------------------------------------------------------
class MailboxIn(BaseModel):
    address: EmailStr
    host: str = Field(pattern=r"^[A-Za-z0-9]([A-Za-z0-9.-]{1,198})[A-Za-z0-9]$")
    password: str = Field(min_length=1, max_length=300)


def _box(ctx: Ctx) -> Mailbox | None:
    return ctx.db.scalar(select(Mailbox).where(Mailbox.firm_id == ctx.firm_id))


def _box_out(b: Mailbox | None) -> dict:
    if b is None:
        return {"connected": False}
    return {"connected": True, "address": b.address, "host": b.host, "checked_at": b.checked_at.isoformat() if b.checked_at else None,
            "error": b.error, "since": b.created_at.isoformat()}


@router.get("/admin/mailbox")
def get_mailbox(ctx: Ctx = Depends(require_firm_admin)):
    return _box_out(_box(ctx))


@router.put("/admin/mailbox")
def connect_mailbox(body: MailboxIn, ctx: Ctx = Depends(require_firm_admin)):
    """Signs in first; nothing is saved unless that works. The password is kept encrypted and never shown again."""
    if not ctx.firm_id:
        raise HTTPException(400, "Sign in as an admin of the firm")
    address, host = body.address.lower(), body.host.lower()
    try:
        at = mailbox.start(host, address, body.password)
    except mailbox.MailError as e:
        raise HTTPException(400, str(e)) from e
    b = _box(ctx)
    same = b is not None and (b.address, b.host) == (address, host)
    if b is None:
        b = Mailbox(firm_id=ctx.firm_id, address=address, host=host, username=address, password_enc="", created_by=ctx.user.id)
        ctx.db.add(b)
    b.address, b.host, b.username, b.password_enc, b.error = address, host, address, encrypt(body.password), None
    if not same:  # with a new password for the same mailbox it goes on where it was
        b.uid_validity, b.last_uid, b.created_at, b.checked_at = at["uid_validity"], at["last_uid"], utcnow(), utcnow()
    ctx.db.flush()
    audit(ctx.db, ctx.user, "mailbox.connect", "mailbox", b.id, after={"address": address, "host": host})
    return _box_out(b)


@router.delete("/admin/mailbox")
def disconnect_mailbox(ctx: Ctx = Depends(require_firm_admin)):
    b = _box(ctx)
    if b:
        audit(ctx.db, ctx.user, "mailbox.disconnect", "mailbox", b.id, before={"address": b.address})
        ctx.db.delete(b)
    return {"ok": True}


@router.post("/admin/mailbox/check")
def check_now(ctx: Ctx = Depends(require_firm_admin)):
    if _box(ctx) is None:
        raise HTTPException(404, "Connect the mailbox first")
    ctx.db.commit()  # the check works in its own transactions
    return mailbox.check(ctx.firm_id)


# ---- what came in --------------------------------------------------------------------------------------------------------
def _may_see(ctx: Ctx, it: InboundItem, ids: list[int] | None) -> bool:
    """An email from someone unknown may be about any client, so only firm admins see it, and whoever of the team sent it on."""
    if it.firm_id != ctx.firm_id:
        return False
    if ids is None:
        return True
    if it.status != "waiting":
        return it.client_id in ids
    return (it.reason == "team" and it.sender == ctx.user.email.lower()) or bool(it.options and set(it.options) <= set(ids))


@router.get("/mail-items")
def mail_items(ctx: Ctx = Depends(current_ctx)):
    """Emails waiting for someone to say whose they are, and the latest others."""
    ids = visible_client_ids(ctx)
    q = select(InboundItem).where(InboundItem.firm_id == ctx.firm_id)
    waiting = [x for x in ctx.db.scalars(q.where(InboundItem.status == "waiting").order_by(InboundItem.id.desc()).limit(300)) if _may_see(ctx, x, ids)]
    done = q.where(InboundItem.status.in_(("filed", "empty")))
    if ids is not None:
        done = done.where(InboundItem.client_id.in_(ids or [0]))
    recent = list(ctx.db.scalars(done.order_by(InboundItem.id.desc()).limit(30)))
    names = dict(ctx.db.execute(select(Client.id, Client.name).where(Client.firm_id == ctx.firm_id)).all())
    held: dict[int, list[dict]] = {}
    for f in ctx.db.scalars(select(InboundFile).where(InboundFile.item_id.in_([x.id for x in waiting] or [0])).order_by(InboundFile.id)):
        held.setdefault(f.item_id, []).append({"id": f.id, "filename": f.filename, "size": f.size})

    def out(x: InboundItem) -> dict:
        return {"id": x.id, "via": x.via, "sender": x.sender, "sender_name": x.sender_name, "subject": x.subject, "text": x.text, "status": x.status, "reason": x.reason,
                "options": [i for i in x.options or [] if i in names], "client_id": x.client_id, "client": names.get(x.client_id), "folder_id": x.folder_id,
                "added": x.added, "same": x.same, "problems": x.problems or [], "files": held.get(x.id, []), "created_at": x.created_at.isoformat()}

    connected = ctx.db.scalar(select(Mailbox.id).where(Mailbox.firm_id == ctx.firm_id)) is not None
    return {"connected": connected, "waiting": [out(x) for x in waiting], "recent": [out(x) for x in recent]}


def _waiting(ctx: Ctx, item_id: int) -> InboundItem:
    it = ctx.db.scalar(select(InboundItem).where(InboundItem.id == item_id).with_for_update())
    if it is None or not _may_see(ctx, it, visible_client_ids(ctx)):
        raise HTTPException(404, "Email not found")
    if it.status != "waiting":
        raise HTTPException(409, "Someone has already dealt with this email. Reload the page.")
    return it


@router.get("/mail-items/{item_id}/files/{file_id}")
def waiting_file(item_id: int, file_id: int, ctx: Ctx = Depends(current_ctx)):
    it = _waiting(ctx, item_id)
    f = ctx.db.get(InboundFile, file_id)
    if f is None or f.item_id != it.id:
        raise HTTPException(404, "File not found")
    return files.send(f.filename, f.storage_key)


class FileIn(BaseModel):
    client_id: int
    remember: bool = False


@router.post("/mail-items/{item_id}/file")
def file_item(item_id: int, body: FileIn, ctx: Ctx = Depends(current_ctx)):
    """This email is of that client. Remembering the sender also files what else waits from them."""
    it = _waiting(ctx, item_id)
    require_any(ctx, body.client_id, "prepare")
    c = ctx.db.get(Client, body.client_id)
    if c.firm_id != it.firm_id:
        raise HTTPException(404, "Client not found")
    if folders.full():
        raise HTTPException(507, "The server's storage is nearly full. Clear received files first.")
    todo = [it]
    if body.remember:
        if it.reason != "unknown":
            raise HTTPException(400, "This sender can't be remembered for one client")
        known = ClientContact(firm_id=c.firm_id, client_id=c.id, name=(it.sender_name or it.sender)[:120], created_by=ctx.user.id,
                              **{"mobile" if it.via == "whatsapp" else "email": it.sender})
        ctx.db.add(known)
        ctx.db.flush()
        audit(ctx.db, ctx.user, "contact.add", "client_contact", known.id, client_id=c.id, after=_contact(known))
        wachat.contact_saved(ctx.db, known)
        todo += ctx.db.scalars(select(InboundItem).where(InboundItem.firm_id == it.firm_id, InboundItem.status == "waiting", InboundItem.reason == "unknown",
                                                         InboundItem.sender == it.sender, InboundItem.id != it.id).order_by(InboundItem.id).with_for_update())
    keys = [k for x in todo for k in inbound.assign(ctx.db, x, c, ctx.user)]
    g = wachat.of(ctx.db, it.firm_id, it.sender) if it.via == "whatsapp" else None
    if g and g.client_id == c.id:
        keys += wachat.filed(ctx.db, g)
    folder = it.folder_id
    ctx.db.commit()  # the held copies go only once the filed ones are saved
    files.remove(keys)
    return {"ok": True, "emails": len(todo), "files": sum(x.added for x in todo), "folder_id": folder}


@router.post("/mail-items/{item_id}/drop")
def drop_item(item_id: int, ctx: Ctx = Depends(current_ctx)):
    """Not for a client. The copies here go; the email stays in the mailbox."""
    it = _waiting(ctx, item_id)
    held = inbound.held(ctx.db, it)
    it.status, it.done_by = "dropped", ctx.user.id
    for f in held:
        ctx.db.delete(f)
    audit(ctx.db, ctx.user, "inbound.drop", "inbound_item", it.id, after={"from": it.sender, "subject": it.subject, "files": [f.filename for f in held]})
    keys = [f.storage_key for f in held]
    ctx.db.commit()
    files.remove(keys)
    return {"ok": True}
