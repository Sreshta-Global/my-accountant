"""Looking up an org's Zoho connection and building a client for it."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Org, ZohoApp, ZohoConnection
from app.zoho.client import ZohoClient, ZohoError


def app_for(db: Session, firm_id: int) -> ZohoApp | None:
    return db.scalar(select(ZohoApp).where(ZohoApp.firm_id == firm_id))


def conn_for(db: Session, org_id: int) -> ZohoConnection | None:
    return db.scalar(select(ZohoConnection).where(ZohoConnection.org_id == org_id))


def client_for(db: Session, org_id: int) -> ZohoClient:
    org = db.get(Org, org_id)
    conn = conn_for(db, org_id)
    if not org or not conn:
        raise ZohoError("This org is not connected to Zoho yet (Admin › Zoho)")
    if conn.status != "connected" or not conn.zoho_org_id:
        raise ZohoError("Finish connecting Zoho in Admin: " + (conn.last_error or "pick the Zoho organization"))
    app = app_for(db, org.firm_id)
    if not app:
        raise ZohoError("The firm's Zoho API client is not set up (Admin › Zoho)")
    return ZohoClient(conn, app)
