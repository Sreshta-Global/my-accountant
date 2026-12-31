"""Signing in with the work tracker: its Super Admin ticks who may use this app, and they need no password here.

The tracker sends the ticked people (PUT /api/tracker/people) and each gets a user, matched by the tracker's own number, else
by email. To sign in, the browser makes a secret and sends only its hash along to the tracker; the tracker, once it knows who
is there, asks this app (server to server, with its key) for a code and sends the browser back with it. The code is of no use
without the browser's secret, works once and for two minutes. The tracker never sees a password of this app, nor this app one of its."""

import base64
import hashlib
import secrets
from datetime import timedelta

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.db import set_tenant
from app.core.security import create_token, verify_totp
from app.models import Firm, PortalUser, TrackerKey, TrackerSignin, User, utcnow

MINUTES = 2
MAX_TRIES = 5
NO_PASSWORD = "!"  # no hash is ever equal to this, so no password opens the account
USE_BUTTON = "Your login is your Work Tracker one. Press Sign in with Work Tracker."


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def connected(db: Session, firm_id: int) -> bool:
    return db.scalar(select(TrackerKey.id).where(TrackerKey.firm_id == firm_id, TrackerKey.revoked_at.is_(None)).limit(1)) is not None


def tracker_only(db: Session, u: User) -> bool:
    """Staff who sign in with the tracker have no second password here. Firm admins keep theirs, for a day the tracker is down."""
    return bool(u.tracker_login) and u.role == "member" and connected(db, u.firm_id)


def address(db: Session, firm: Firm | None) -> str | None:
    """Where the login page sends people, once somebody may sign in that way."""
    if firm is None or not firm.tracker_url:
        return None
    set_tenant(db, firm.id)
    anyone = select(User.id).where(User.firm_id == firm.id, User.tracker_login, User.is_active).limit(1)
    return firm.tracker_url.rstrip("/") if db.scalar(anyone) and connected(db, firm.id) else None


# ---- who may ---------------------------------------------------------------------------------------------------------
class TickedIn(BaseModel):
    id: int
    name: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=3, max_length=254)
    is_active: bool


class PeopleIn(BaseModel):
    people: list[TickedIn] = Field(max_length=1000)  # everyone ticked; whoever is left out can't sign in this way


def _last_admin(db: Session, u: User) -> bool:
    others = select(User.id).where(User.firm_id == u.firm_id, User.role == "firm_admin", User.is_active, User.id != u.id).limit(1)
    return u.role == "firm_admin" and u.is_active and db.scalar(others) is None


def _switch(db: Session, u: User, on: bool, log) -> None:
    if u.is_active != on and (on or not _last_admin(db, u)):
        u.is_active = on
        log("user.active", "user", u.id, after={"is_active": on})


def people(db: Session, firm_id: int, body: PeopleIn, log) -> dict:
    """Brings the ticked people in line. Writes only what differs. Says how each stands: ready, off, client or taken."""
    mine = list(db.scalars(select(User).where(User.firm_id == firm_id, User.role.in_(("firm_admin", "member")))))
    by_id = {u.tracker_user_id: u for u in mine if u.tracker_user_id}
    by_email = {u.email.lower(): u for u in mine}
    ticked = {p.id for p in body.people}
    out, kept = {}, set()
    for p in body.people:
        email = p.email.strip().lower()
        u = by_id.get(p.id)
        if u is None and (u := by_email.get(email)) is not None and u.tracker_login and u.tracker_user_id in ticked:  # someone else's still
            out[p.id] = "taken"
            continue
        free = email in by_email or (db.scalar(select(User.id).where(func.lower(User.email) == email)) is None)
        client = db.scalar(select(PortalUser.id).where(PortalUser.firm_id == firm_id, func.lower(PortalUser.email) == email)) is not None
        if u is None:
            if client or not free:
                out[p.id] = "client" if client else "taken"
                continue
            if not p.is_active:
                out[p.id] = "off"
                continue
            u = User(firm_id=firm_id, email=email, name=p.name.strip(), password_hash=NO_PASSWORD, role="member")
            db.add(u)
            db.flush()
            by_email[email] = u
            log("user.create", "user", u.id, after={"email": email, "role": "member"})
        elif u.email.lower() != email and email not in by_email and free and not client:  # the email was changed in the tracker
            log("user.email", "user", u.id, after={"email": email, "before": u.email})
            by_email.pop(u.email.lower(), None)
            by_email[email] = u
            u.email = email
        if u.tracker_user_id != p.id or not u.tracker_login:
            u.tracker_user_id, u.tracker_login = p.id, True
            log("user.login_allowed", "user", u.id)
        kept.add(u.id)
        _switch(db, u, p.is_active, log)
        out[p.id] = "ready" if u.is_active else "off"
    for u in mine:
        if u.tracker_login and u.id not in kept:
            own = u.role == "firm_admin" and u.password_hash != NO_PASSWORD
            u.tracker_login = None if own else False  # False: closed until ticked again
            log("user.login_stopped", "user", u.id)
            if not own:
                _switch(db, u, False, log)
    db.flush()
    return out


# ---- signing in ------------------------------------------------------------------------------------------------------
class AskIn(BaseModel):
    id: int
    challenge: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


def ask(db: Session, firm_id: int, body: AskIn) -> str:
    u = db.scalar(select(User).where(User.firm_id == firm_id, User.tracker_user_id == body.id, User.tracker_login, User.is_active))
    if u is None:
        raise HTTPException(404, "This person has no login in My Accountant")
    db.execute(delete(TrackerSignin).where(TrackerSignin.firm_id == firm_id, TrackerSignin.expires_at < utcnow()))
    code = secrets.token_urlsafe(32)
    db.add(TrackerSignin(firm_id=firm_id, user_id=u.id, code_hash=_hash(code), challenge=body.challenge, expires_at=utcnow() + timedelta(minutes=MINUTES)))
    db.flush()
    return code


class FinishIn(BaseModel):
    code: str = Field(max_length=100)
    secret: str = Field(max_length=200)
    totp: str | None = Field(None, max_length=10)


def finish(db: Session, body: FinishIn, ip: str | None) -> dict:
    gone = HTTPException(401, "This sign-in took too long or was already used. Please press Sign in with Work Tracker again.")
    set_tenant(db, None, True)  # find the code across firms, then work inside its firm only
    s = db.scalar(select(TrackerSignin).where(TrackerSignin.code_hash == _hash(body.code)).with_for_update())
    if s is None:
        raise gone
    set_tenant(db, s.firm_id)
    u = db.get(User, s.user_id)
    made = base64.urlsafe_b64encode(hashlib.sha256(body.secret.encode()).digest()).decode().rstrip("=")
    ok = s.expires_at > utcnow() and s.tries < MAX_TRIES and secrets.compare_digest(made, s.challenge)
    if not ok or not u or not u.is_active or not u.tracker_login or not connected(db, s.firm_id):
        db.delete(s)
        db.commit()  # one try with a wrong secret ends the code; the error below would undo that
        raise gone
    if u.totp_secret:
        if not body.totp:
            return {"mfa_required": True}
        if not verify_totp(u.totp_secret, body.totp):
            s.tries += 1
            db.commit()
            raise HTTPException(401, "The 6-digit code is wrong")
    db.delete(s)
    audit(db, u, "auth.login", "user", u.id, after={"with": "work tracker"}, ip=ip)
    return {"token": create_token(u.id)}
