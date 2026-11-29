"""Deleting a client: app data only, typed-name confirm, audit kept, other clients untouched."""

import time

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.db import db_session
from app.core.storage import storage
from app.main import app
from app.models import AuditEvent, Client, LedgerAccount, Upload
from tests.test_bills import COA, PW, SHEET_BILL, VENDORS


def test_delete_client():
    c = TestClient(app)
    h = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": "admin@sreshta.local", "password": PW}).json()["token"]}
    cid = c.post("/api/admin/clients", headers=h, json={"name": "Throwaway Test Co"}).json()["id"]
    oid = c.post(f"/api/admin/clients/{cid}/orgs", headers=h, json={"name": "Throwaway (Zoho Books)"}).json()["id"]
    url = f"/api/admin/orgs/{oid}/deposit-accounts"
    prev = c.post(f"{url}/chart-of-accounts", headers=h, files={"file": ("coa.csv", COA.encode(), "text/csv")}).json()
    assert c.post(f"{url}/import", headers=h, json={"upload_id": prev["upload_id"], "names": ["HDFC Current A/c"]}).status_code == 200
    assert c.post(f"/api/orgs/{oid}/vendors/import", headers=h, files={"file": ("V.csv", VENDORS.encode(), "text/csv")}).status_code == 200
    r = c.post(f"/api/clients/{cid}/bill-batches", headers=h, data={"org_id": str(oid), "name": "t"},
               files=[("files", ("hosting.csv", SHEET_BILL.encode(), "text/csv"))])
    assert r.status_code == 200, r.text
    for _ in range(300):
        if c.get(f"/api/bill-batches/{r.json()['id']}", headers=h).json()["status"] in ("ready", "failed"):
            break
        time.sleep(0.1)
    with db_session(platform_admin=True) as db:
        keys = list(db.scalars(select(Upload.storage_key).where(Upload.client_id == cid)))
        others = db.scalar(select(func.count()).select_from(LedgerAccount).where(LedgerAccount.org_id != oid))
    assert keys and all(storage.path(k).exists() for k in keys)

    p = c.get(f"/api/admin/clients/{cid}/delete-preview", headers=h).json()
    assert p["blockers"] == [] and p["counts"]["bills"] == 1 and p["counts"]["vendors"] == 3 and p["counts"]["uploads"] == len(keys)
    assert c.post(f"/api/admin/clients/{cid}/delete", headers=h, json={"confirm_name": "Throwaway"}).status_code == 400

    r = c.post(f"/api/admin/clients/{cid}/delete", headers=h, json={"confirm_name": " throwaway test co "})
    assert r.status_code == 200, r.text
    assert r.json()["files"] == len(keys)
    assert all(not storage.path(k).exists() for k in keys)
    assert cid not in [x["id"] for x in c.get("/api/admin/clients", headers=h).json()]
    with db_session(platform_admin=True) as db:
        assert db.get(Client, cid) is None
        assert db.scalar(select(func.count()).select_from(LedgerAccount).where(LedgerAccount.org_id != oid)) == others
        ev = db.scalar(select(AuditEvent).where(AuditEvent.action == "client.delete", AuditEvent.client_id == cid))
        assert ev and ev.before["name"] == "Throwaway Test Co" and ev.before["counts"]["bills"] == 1
        assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.client_id == cid)) > 1  # history kept
    assert c.get(f"/api/admin/clients/{cid}/delete-preview", headers=h).status_code == 404
