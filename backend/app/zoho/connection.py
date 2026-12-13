"""Looking up the firm's Zoho sign-ins, an org's link to a Zoho organization, and building a client for it.

A firm can sign in with several Zoho accounts (each on its own data center). A link remembers the sign-in that
reaches its organization; if that sign-in was removed, any connected sign-in that sees the organization is used.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Org, ZohoApp, ZohoConnection, ZohoLogin
from app.zoho.client import ZohoClient, ZohoError


def app_for(db: Session, firm_id: int) -> ZohoApp | None:
    return db.scalar(select(ZohoApp).where(ZohoApp.firm_id == firm_id))


def logins_for(db: Session, firm_id: int) -> list[ZohoLogin]:
    return list(db.scalars(select(ZohoLogin).where(ZohoLogin.firm_id == firm_id).order_by(ZohoLogin.id)))


def sees(login: ZohoLogin, zoho_org_id: str) -> bool:
    return any(o.get("organization_id") == zoho_org_id for o in login.organizations or [])


def login_of(db: Session, conn: ZohoConnection) -> ZohoLogin | None:
    """The sign-in that reaches this link's organization."""
    login = db.get(ZohoLogin, conn.login_id) if conn.login_id else None
    if login and login.firm_id == conn.firm_id:
        return login
    found = [lg for lg in logins_for(db, conn.firm_id) if sees(lg, conn.zoho_org_id)]
    return next((lg for lg in found if lg.status == "connected"), found[0] if found else None)


def conn_for(db: Session, org_id: int) -> ZohoConnection | None:
    return db.scalar(select(ZohoConnection).where(ZohoConnection.org_id == org_id))


def client_for(db: Session, org_id: int) -> ZohoClient:
    org = db.get(Org, org_id)
    conn = conn_for(db, org_id)
    if not org or not conn:
        raise ZohoError("This org is not linked to a Zoho organization yet (Admin › Zoho Books)")
    app = app_for(db, org.firm_id)
    if not app:
        raise ZohoError("The firm's Zoho API client is not set up (Admin › Zoho Books)")
    login = login_of(db, conn)
    if not login:
        raise ZohoError(f"No Zoho sign-in reaches {conn.zoho_org_name or 'this organization'}; sign in to that Zoho account in Admin › Zoho Books")
    if login.status != "connected":
        raise ZohoError(login.last_error or "Sign in to Zoho again (Admin › Zoho Books)")
    if conn.login_id != login.id:
        conn.login_id = login.id
    z = ZohoClient(login, app, conn.zoho_org_id)
    z.org_id = org.id
    return z
