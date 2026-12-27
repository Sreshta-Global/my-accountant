"""A client without Zoho or Tally: accounts from our Excel list, bills and sales from files, vendors and customers added in the app, Excel out."""

import io
import time

import openpyxl
from fastapi.testclient import TestClient

from app.main import app
from tests.test_bills import ELECTRICAL, PW, text_pdf, wait_ready
from tests.test_sales import ACME, PDF_INVOICE


def test_work_without_zoho_or_tally():
    c = TestClient(app)
    login = lambda e: {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": e, "password": PW}).json()["token"]}
    h, staff = login("admin@sreshta.local"), login("staff@sreshta.local")
    cid = c.post("/api/admin/clients", headers=h, json={"name": "Files Only LLP"}).json()["id"]
    (org,) = next(x for x in c.get("/api/auth/me", headers=h).json()["clients"] if x["id"] == cid)["orgs"]
    assert org["books"] is None and org["name"] == "Files Only LLP"
    # adding a books company by hand uses the same one
    assert c.post(f"/api/admin/clients/{cid}/orgs", headers=h, json={"name": "Files Only LLP"}).json()["id"] == org["id"]

    # the usual accounts, from our own Excel list
    assert c.get("/api/admin/chart-of-accounts/template", headers=staff).status_code == 403
    xls = c.get("/api/admin/chart-of-accounts/template", headers=h).content
    assert [x.value for x in openpyxl.load_workbook(io.BytesIO(xls)).active[1]][:2] == ["Account Name", "Account Type"]
    url = f"/api/admin/orgs/{org['id']}/deposit-accounts"
    p = c.post(f"{url}/chart-of-accounts", headers=h, files={"file": ("list.xlsx", xls, "application/octet-stream")}).json()
    names = [a["name"] for a in p["accounts"] if a["suggested"]]
    assert "Cash" in names and "Bank account (rename)" in names and "Rent" not in names
    assert c.post(f"{url}/import", headers=h, json={"upload_id": p["upload_id"], "names": names}).status_code == 200
    ledgers = {a["name"]: a for a in c.get(f"/api/admin/orgs/{org['id']}/ledger-accounts", headers=h).json()}
    assert {"Rent", "Sales", "Purchases"} <= set(ledgers)

    # bills: the vendor is added to the client's own list, by someone who may prepare bills
    c.put(f"/api/clients/{cid}/gstin", headers=h, json={"gstin": "29AAHFH4321K1ZG"})
    r = c.post(f"/api/clients/{cid}/bill-batches", headers=h, data={"org_id": str(org["id"])}, files=[("files", ("a.pdf", text_pdf(ELECTRICAL), "application/pdf"))])
    bid = r.json()["id"]
    wait_ready(c, h, bid)
    m = c.get(f"/api/bill-batches/{bid}/missing-vendors", headers=h).json()
    assert m["own"] is True and m["linked"] is False and len(m["vendors"]) == 1
    ask = {"vendors": [{k: m["vendors"][0][k] for k in ("gstin", "name", "bill_ids")}]}
    assert c.post(f"/api/bill-batches/{bid}/create-vendors", headers=staff, json=ask).status_code in (403, 404)
    r = c.post(f"/api/bill-batches/{bid}/create-vendors", headers=h, json=ask).json()
    assert r["created"] == 1 and r["results"][0]["bills"] == 1, r
    assert c.post(f"/api/bill-batches/{bid}/create-vendors", headers=h, json=ask).json()["found"] == 1  # not twice
    bill = c.get(f"/api/bill-batches/{bid}/review", headers=h).json()["bills"][0]
    assert bill["vendor_id"] == r["results"][0]["vendor_id"]
    again = c.post(f"/api/bill-batches/{bid}/create-vendors", headers=h, json={"vendors": [{"name": ask["vendors"][0]["name"].upper()}]}).json()
    assert again["results"][0]["result"] == "skipped"  # same name, no GSTIN: a person decides

    # sales: the same with customers, then approved and downloaded
    r = c.post(f"/api/clients/{cid}/sales-batches", headers=h, data={"org_id": str(org["id"])}, files=[("files", ("s.pdf", text_pdf(PDF_INVOICE), "application/pdf"))])
    sid = r.json()["id"]
    for _ in range(300):
        if c.get(f"/api/sales-batches/{sid}", headers=h).json()["status"] in ("ready", "failed"):
            break
        time.sleep(0.1)
    inv = c.get(f"/api/sales-batches/{sid}/review", headers=h).json()["invoices"][0]
    r = c.post(f"/api/sales-batches/{sid}/create-customers", headers=h,
               json={"customers": [{"gstin": inv["customer_gstin"], "name": "Acme Trading Pvt Ltd", "invoice_ids": [inv["id"]]}]}).json()
    assert r["created"] == 1
    inv = c.get(f"/api/sales-batches/{sid}/review", headers=h).json()["invoices"][0]
    assert inv["customer_id"] == r["results"][0]["customer_id"] and not any("customer" in x for x in inv["problems"])
    body = {k: inv[k] for k in ("customer_id", "invoice_no", "invoice_date", "place_of_supply", "inter_state", "lines", "total")}
    r = c.put(f"/api/sales-invoices/{inv['id']}", headers=h, json={**body, "account_id": ledgers["Sales"]["id"]})
    assert r.status_code == 200, r.text
    r = c.post(f"/api/sales-invoices/{inv['id']}/approve", headers=h)
    assert r.status_code == 200, r.text
    assert "zoho" not in c.get(f"/api/sales-batches/{sid}/excel", headers=h).headers["content-disposition"].lower()
    assert ACME == inv["customer_gstin"]
