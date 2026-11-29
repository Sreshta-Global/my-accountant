"""Looking up the firm's Zoho sign-in, an org's link to a Zoho organization, and building a client for it."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Org, ZohoApp, ZohoConnection, ZohoLogin
from app.zoho.client import ZohoClient, ZohoError


def app_for(db: Session, firm_id: int) -> ZohoApp | None:
    return db.scalar(select(ZohoApp).where(ZohoApp.firm_id == firm_id))


def login_for(db: Session, firm_id: int) -> ZohoLogin | None:
    return db.scalar(select(ZohoLogin).where(ZohoLogin.firm_id == firm_id))


def conn_for(db: Session, org_id: int) -> ZohoConnection | None:
    return db.scalar(select(ZohoConnection).where(ZohoConnection.org_id == org_id))


def client_for(db: Session, org_id: int) -> ZohoClient:
    org = db.get(Org, org_id)
    conn = conn_for(db, org_id)
    if not org or not conn:
        raise ZohoError("This org is not linked to a Zoho organization yet (Admin › Zoho Books)")
    login, app = login_for(db, org.firm_id), app_for(db, org.firm_id)
    if not app:
        raise ZohoError("The firm's Zoho API client is not set up (Admin › Zoho Books)")
    if not login:
        raise ZohoError("Sign in to Zoho first (Admin › Zoho Books)")
    if login.status != "connected":
        raise ZohoError(login.last_error or "Sign in to Zoho again (Admin › Zoho Books)")
    return ZohoClient(login, app, conn.zoho_org_id)
