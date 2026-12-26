"""Connecting the firm's WhatsApp number, and the address MSG91 calls when a message comes."""

import hashlib
import json
import secrets

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.mailbox import mobile
from app.core.audit import audit
from app.core.config import get_settings
from app.core.crypto import encrypt
from app.core.db import get_db, set_tenant
from app.core.deps import Ctx, require_firm_admin
from app.models import WaAccount
from app.portal import whatsapp

router = APIRouter(prefix="/api", tags=["whatsapp"])
HOOK = "/api/hooks/whatsapp"
MAX_CALL = 256 * 1024  # a call carries links to files, never the files


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _account(ctx: Ctx) -> WaAccount | None:
    return ctx.db.scalar(select(WaAccount).where(WaAccount.firm_id == ctx.firm_id))


def _out(a: WaAccount | None, **more) -> dict:
    if a is None:
        return {"connected": False}
    return {"connected": True, "number": a.number, "reply": a.reply, "seen_at": a.seen_at.isoformat() if a.seen_at else None, "error": a.error,
            "hook": get_settings().public_api_url.rstrip("/") + HOOK, **more}


@router.get("/admin/whatsapp")
def get_whatsapp(ctx: Ctx = Depends(require_firm_admin)):
    return _out(_account(ctx))


class WhatsAppIn(BaseModel):
    number: str = Field(max_length=30)
    authkey: str = Field(min_length=10, max_length=300, pattern=r"^[\x21-\x7e]+$")


@router.put("/admin/whatsapp")
def connect_whatsapp(body: WhatsAppIn, ctx: Ctx = Depends(require_firm_admin)):
    """The webhook's own key is shown once, to paste into MSG91."""
    if not ctx.firm_id:
        raise HTTPException(400, "Sign in as an admin of the firm")
    number = mobile(body.number)
    if not number:
        raise HTTPException(400, "Type the office WhatsApp number")
    key, a = "mah_" + secrets.token_urlsafe(32), _account(ctx)
    if a is None:
        a = WaAccount(firm_id=ctx.firm_id, created_by=ctx.user.id)
        ctx.db.add(a)
    a.number, a.authkey_enc, a.hook_hash, a.error, a.seen_at = number, encrypt(body.authkey), _hash(key), None, None
    ctx.db.flush()
    audit(ctx.db, ctx.user, "whatsapp.connect", "wa_account", a.id, after={"number": number})
    return _out(a, key=key)


class ReplyIn(BaseModel):
    reply: bool


@router.patch("/admin/whatsapp")
def set_reply(body: ReplyIn, ctx: Ctx = Depends(require_firm_admin)):
    a = _account(ctx)
    if a is None:
        raise HTTPException(404, "Connect the number first")
    a.reply = body.reply
    audit(ctx.db, ctx.user, "whatsapp.reply", "wa_account", a.id, after={"reply": a.reply})
    return _out(a)


@router.delete("/admin/whatsapp")
def disconnect_whatsapp(ctx: Ctx = Depends(require_firm_admin)):
    a = _account(ctx)
    if a:
        audit(ctx.db, ctx.user, "whatsapp.disconnect", "wa_account", a.id, before={"number": a.number})
        ctx.db.delete(a)
    return {"ok": True}


async def _body(request: Request) -> bytes:
    out = b""
    async for part in request.stream():
        out += part
        if len(out) > MAX_CALL:
            raise HTTPException(413, "Too large")
    return out


@router.post("/hooks/whatsapp")
def hook(raw: bytes = Depends(_body), x_webhook_key: str = Header(""), db: Session = Depends(get_db)):
    """Answers at once; the file is fetched later. What isn't understood is still answered with OK, or MSG91 stops calling."""
    set_tenant(db, None, True)  # find the number across firms, then work inside its firm only
    a = db.scalar(select(WaAccount).where(WaAccount.hook_hash == _hash(x_webhook_key))) if x_webhook_key.startswith("mah_") else None
    if a is None:
        raise HTTPException(401, "Key missing or not valid")
    set_tenant(db, a.firm_id)
    try:
        body = json.loads(raw)
    except ValueError:
        body = None
    return {"ok": True, "taken": whatsapp.note(db, a, body)}
