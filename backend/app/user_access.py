"""Who opens which client: the levels staff have, the work tracker's list when it is in use, and leaving the firm.

A level covers every module except Connect and Admin, which are for firm admins only, and Payroll, which is given on its own
(app.api.payroll) and goes away with the rest when a client is closed to someone. The tracker's list (app.api.tracker)
rules only the people and clients that are in both apps: people by email, clients by PAN. The rest is set here, in Admin."""

from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.auth import client_pan
from app.core.audit import audit
from app.models import MODULES, Client, Grant, TrackerKey, User

LEVELS = {"prepare": ("view", "prepare"), "full": ("view", "prepare", "approve", "post")}
Level = Literal["prepare", "full"]


def permissions(level: str) -> set[tuple[str, str]]:
    return {(m, a) for m in MODULES if m not in ("admin", "payroll") for a in LEVELS[level]}


def _grants(db: Session, firm_id: int) -> dict[tuple[int, int], set[tuple[str, str]]]:
    out: dict = {}
    for g in db.scalars(select(Grant).where(Grant.firm_id == firm_id, Grant.module != "payroll")):
        out.setdefault((g.user_id, g.client_id), set()).add((g.module, g.action))
    return out


def follows(db: Session, firm_id: int) -> dict[str, set[int]]:
    """The people and clients the tracker's list rules now."""
    k = db.scalar(select(TrackerKey).where(TrackerKey.firm_id == firm_id, TrackerKey.revoked_at.is_(None)).order_by(TrackerKey.id.desc()))
    got = (k.access if k else None) or {}
    return {"users": set(got.get("users", [])), "clients": set(got.get("clients", []))}


# ---- the tracker's list ----------------------------------------------------------------------------------------------
class PersonIn(BaseModel):
    email: str = Field(max_length=254)
    super_admin: bool
    is_active: bool
    clients: dict[str, Level] = Field(max_length=5000)  # PAN: level. Empty for a super admin, who opens all


class AccessIn(BaseModel):
    people: list[PersonIn] = Field(max_length=1000)
    pans: list[str] = Field(max_length=5000)  # every client of the tracker, so that a client left out for a person is closed to them


def _by_pan(db: Session, firm_id: int, pans: set[str]) -> dict[int, str]:
    return {c.id: p for c in db.scalars(select(Client).where(Client.firm_id == firm_id)) if (p := client_pan(c)) in pans}


def report(db: Session, firm_id: int) -> dict:
    """Who has what here, for the tracker to compare before its list is put to use, and to start from."""
    clients = {c.id: c for c in db.scalars(select(Client).where(Client.firm_id == firm_id).order_by(Client.name))}
    grants = _grants(db, firm_id)
    people = []
    for u in db.scalars(select(User).where(User.firm_id == firm_id).order_by(User.name)):
        mine = {cid: "full" if any(a in ("approve", "post") for _, a in have) else "prepare"
                for (uid, cid), have in grants.items() if uid == u.id and cid in clients and have}
        people.append({"email": u.email.lower(), "name": u.name, "firm_admin": u.role == "firm_admin", "is_active": u.is_active, "closed": u.tracker_login is False,
                       "clients": [{"name": clients[i].name, "pan": client_pan(clients[i]), "level": lv} for i, lv in mine.items()]})
    return {"people": people, "clients": [{"name": c.name, "pan": client_pan(c)} for c in clients.values()]}


def apply(db: Session, firm_id: int, key: TrackerKey, body: AccessIn, log) -> dict:
    """Brings the people and clients that are in both apps in line. Writes only what differs, so it can run every minute.

    The firm always keeps a firm admin: when the list would leave none, the ones there are stay as they are."""
    sent = {p.email.strip().lower(): p for p in body.people}
    users = {u.email.lower(): u for u in db.scalars(select(User).where(User.firm_id == firm_id, User.role.in_(("firm_admin", "member"))))}
    both = [(users[e], p) for e, p in sent.items() if e in users]
    ruled = _by_pan(db, firm_id, set(body.pans))
    after = {u.id: (u.role == "firm_admin" and u.is_active) for u in users.values()}
    after.update({u.id: p.super_admin and p.is_active and u.tracker_login is not False for u, p in both})
    safe = any(after.values())
    grants = _grants(db, firm_id)
    for u, p in both:
        role, active = ("firm_admin" if p.super_admin else "member"), p.is_active and u.tracker_login is not False  # not ticked for this app any more (app.signin)
        if not safe and u.role == "firm_admin" and u.is_active:
            continue
        if (u.role, u.is_active) != (role, active):
            log("user.access", "user", u.id, after={"role": role, "is_active": active, "before": {"role": u.role, "is_active": u.is_active}})
            u.role, u.is_active = role, active
        if p.super_admin:
            continue
        for cid, pan in ruled.items():
            want = permissions(p.clients[pan]) if pan in p.clients else set()
            have = grants.get((u.id, cid), set())
            if want == have:
                continue
            gone = delete(Grant).where(Grant.user_id == u.id, Grant.client_id == cid)
            db.execute(gone.where(Grant.module != "payroll") if want else gone)
            db.add_all(Grant(firm_id=firm_id, user_id=u.id, client_id=cid, module=m, action=a) for m, a in sorted(want))
            log("grants.set", "user", u.id, client_id=cid, after={"level": p.clients.get(pan, "none")})
    now = {"users": sorted(u.id for u, _ in both), "clients": sorted(ruled)}
    if key.access != now:
        key.access = now
    db.flush()
    return {"kept_admin": not safe}


# ---- switching off and deleting ---------------------------------------------------------------------------------------
def check_admins_left(db: Session, firm_id: int, leaving: User) -> None:
    others = select(User.id).where(User.firm_id == firm_id, User.role == "firm_admin", User.is_active, User.id != leaving.id)
    if leaving.role == "firm_admin" and leaving.is_active and db.scalar(others.limit(1)) is None:
        raise HTTPException(409, "This is the only firm admin. Make someone else a firm admin first.")


def remove(db: Session, actor: User, u: User) -> None:
    """For someone who has done nothing here. The database refuses the rest, so that no record loses its author."""
    check_admins_left(db, u.firm_id, u)
    who = {"email": u.email, "name": u.name, "role": u.role}
    uid = u.id
    try:
        with db.begin_nested():
            db.execute(delete(Grant).where(Grant.user_id == uid))
            db.execute(delete(User).where(User.id == uid).execution_options(synchronize_session=False))
    except IntegrityError as exc:
        raise HTTPException(409, f"{who['name']} has work recorded here, so the name must stay on it. Use Switch off instead.") from exc
    db.expunge(u)
    audit(db, actor, "user.delete", "user", uid, before=who)
