"""Signing clients in. Their token has its own purpose, so the staff API refuses it and this one refuses a staff token."""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import decrypt
from app.core.db import get_db, set_tenant
from app.core.deps import bearer
from app.core.security import verify_password, verify_totp
from app.models import AuditEvent, PortalAccess, PortalUser

PURPOSE = "portal"
SESSION_HOURS = 8
MAX_FAILED = 5
LOCK_MINUTES = 15
INVITE_DAYS = 7
MIN_PASSWORD = 10


def now() -> datetime:
    return datetime.now(timezone.utc)


def make_token(u: PortalUser) -> str:
    s = get_settings()
    return jwt.encode({"sub": str(u.id), "purpose": PURPOSE, "v": u.token_version, "exp": now() + timedelta(hours=SESSION_HOURS)},
                      s.jwt_secret, s.jwt_algorithm)


def log(db: Session, u: PortalUser, action: str, entity_type: str, entity_id=None, *, client_id: int | None = None,
        after: dict | None = None, ip: str | None = None) -> None:
    """The same audit trail as staff. user_id stays empty: it numbers staff, not clients."""
    db.add(AuditEvent(firm_id=u.firm_id, client_id=client_id, user_id=None, user_email=u.email, action=f"portal.{action}",
                      entity_type=entity_type, entity_id=None if entity_id is None else str(entity_id), after=after, ip=ip))
    db.flush()


def login(db: Session, email: str, password: str, totp: str | None, ip: str | None) -> dict | None:
    """None when no client has this email. A wrong try is saved (committed) before the refusal, so that it counts."""
    set_tenant(db, None, True)  # the firm isn't known yet
    u = db.scalar(select(PortalUser).where(func.lower(PortalUser.email) == email.strip().lower()).with_for_update())
    if u is None:
        set_tenant(db, None)
        return None
    set_tenant(db, u.firm_id)
    if u.locked_until and u.locked_until > now():
        raise HTTPException(429, f"Too many wrong tries. Wait {LOCK_MINUTES} minutes and try again.")
    ok = u.is_active and bool(u.password_hash) and verify_password(password, u.password_hash)
    if ok and u.totp_secret_enc and not totp:
        return {"mfa_required": True}
    code_ok = not u.totp_secret_enc or verify_totp(decrypt(u.totp_secret_enc), totp or "")
    if not ok or not code_ok:
        u.failed_logins += 1
        if u.failed_logins >= MAX_FAILED:
            u.failed_logins, u.locked_until = 0, now() + timedelta(minutes=LOCK_MINUTES)
        log(db, u, "login_failed", "portal_user", u.id, ip=ip)
        db.commit()
        raise HTTPException(401, "Email or password is wrong" if not ok else "The 6-digit code is wrong")
    u.failed_logins, u.locked_until, u.last_login_at = 0, None, now()
    log(db, u, "login", "portal_user", u.id, ip=ip)
    return {"token": make_token(u), "portal": True}


def new_invite(u: PortalUser) -> str:
    """A one-time key for the link where the person chooses a password. Only its hash is kept."""
    key = secrets.token_urlsafe(32)
    u.invite_hash = hashlib.sha256(key.encode()).hexdigest()
    u.invite_expires_at = now() + timedelta(days=INVITE_DAYS)
    return key


def by_invite(db: Session, key: str) -> PortalUser:
    set_tenant(db, None, True)
    u = db.scalar(select(PortalUser).where(PortalUser.invite_hash == hashlib.sha256(key.encode()).hexdigest()).with_for_update())
    if u is None or not u.is_active or not u.invite_expires_at or u.invite_expires_at < now():
        raise HTTPException(410, "This link has been used or has expired. Ask your accountant for a new one.")
    set_tenant(db, u.firm_id)
    return u


@dataclass
class PortalCtx:
    db: Session
    user: PortalUser
    ip: str | None
    access: dict[int, str]  # client id -> admin | staff

    @property
    def needs_mfa(self) -> bool:
        return "admin" in self.access.values() and not self.user.totp_secret_enc

    def level(self, client_id: int) -> str:
        """404 for any company that isn't theirs, so ids can't be probed."""
        lv = self.access.get(client_id)
        if lv is None:
            raise HTTPException(404, "Not found")
        return lv


def signed_in(request: Request, creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> PortalCtx:
    """Signed in, but perhaps still to set up the authenticator: only for the routes that do that."""
    s = get_settings()
    try:
        data = jwt.decode(creds.credentials if creds else "", s.jwt_secret, algorithms=[s.jwt_algorithm])
    except jwt.PyJWTError:
        data = {}
    if data.get("purpose") != PURPOSE:
        raise HTTPException(401, "Not signed in")
    set_tenant(db, None, True)
    u = db.get(PortalUser, int(data["sub"]))
    if u is None or not u.is_active or u.token_version != data.get("v"):
        raise HTTPException(401, "Not signed in")
    set_tenant(db, u.firm_id)
    access = {a.client_id: a.level for a in db.scalars(select(PortalAccess).where(PortalAccess.portal_user_id == u.id))}
    return PortalCtx(db=db, user=u, ip=request.client.host if request.client else None, access=access)


def portal_ctx(ctx: PortalCtx = Depends(signed_in)) -> PortalCtx:
    if ctx.needs_mfa:
        raise HTTPException(403, "Set up your authenticator app first")
    return ctx
