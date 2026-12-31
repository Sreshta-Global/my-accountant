"""Zoho Books: firm API client, connecting an org, syncing masters, banking from Zoho and posting, all against a stand-in Zoho."""

import json
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlalchemy import select
from fastapi.testclient import TestClient

from app.main import app
from app.zoho import client as zc

PW = "ChangeMe-2026!"
API = "https://www.zohoapis.in/books/v3"
BUYER = "29AAKFH1234M1Z4"
ZORG = "900001"

SHEET_BILL = f"""Tax Invoice,,
Cloud Hosting Co,,
GSTIN,27AAJCA1234B1Z9,
Bill to GSTIN,{BUYER},
Invoice Number,CH-2026-889,
Invoice Date,2026-10-03,
Description,Hosting October,
Subtotal,2500.00,
IGST 18%,450.00,
Total Amount,2950.00,
"""
CAFE = """Hotel Annapoorna,,
Bill No,7781,
Date,2026-10-05,
Meals for staff meeting,,
Sub Total,1000.00,
Grand Total,1050.00,
"""


class FakeZoho:
    """Just enough of Zoho Books for the app: OAuth, lists with paging, categorize, bills, expenses, attachments."""

    def __init__(self):
        self.calls: list[tuple[str, str, dict, object]] = []
        self.fail_once_401 = {"/chartofaccounts"}
        self.refreshes = 0
        self.down = False
        self.zbills: list[dict] = []  # bills "in Zoho": what the app posted
        self.contacts: list[dict] = []  # vendors the app created
        self.customers: list[dict] = []  # customers the app created
        self.zinvoices: list[dict] = [{"invoice_id": "SI0", "invoice_number": "S-099", "customer_name": "Acme Trading Pvt Ltd",
                                       "customer_id": "C1", "date": "2026-10-01", "total": 590, "status": "sent"}]
        self.books: dict | None = None  # {"bill": {id: doc}, "invoice": {...}, "expense": {...}}: served for date-range lists
        self.tds: list[dict] = []  # TDS rates set up in Zoho (Settings > Taxes > TDS)
        self.endless_customers = False  # a retail org with more customers than a sync reads
        self.itc_ledgers: dict[tuple[str, str], list[dict]] = {}  # (account id, name) -> entries: input tax ledgers, when set
        self.booked: dict[str, list[dict]] = {}  # bank account id -> categorized transactions (Banking history)
        self.expenses: list[dict] = []  # expenses listed by /expenses without a date range
        self.extra_banks: list[dict] = []  # more bank accounts (each also in the chart of accounts)
        self.extra_accounts: list[dict] = []  # more chart of accounts rows
        self.uncat: dict[str, list[dict]] = {}  # more uncategorized lines per bank account id
        self.more_invoices: list[dict] = []  # more open invoices
        self.ledger_rows: list[dict] | None = None  # the Account Transactions report's rows, in place of the usual ones
        self.report_down = False  # the Account Transactions report answers with an empty body

    def __call__(self, req: httpx.Request) -> httpx.Response:
        url = req.url
        q = {k: v for k, v in url.params.items()}
        if url.host in ("accounts.zoho.in", "accounts.zoho.com"):
            assert not ({"client_secret", "refresh_token", "code", "token"} & set(q)), "secrets must not go in the URL"
            q.update(parse_qs(req.content.decode()) and {k: v[0] for k, v in parse_qs(req.content.decode()).items()})
        path = url.path
        body = None
        if req.method == "POST" and req.headers.get("content-type", "").startswith("application/json"):
            body = json.loads(req.content)
        elif req.method == "POST" and "multipart" in req.headers.get("content-type", ""):
            body = req.content
        if self.down and url.host == "www.zohoapis.in":
            raise httpx.ConnectError("down")  # no answer at all
        self.calls.append((req.method, path, q, body))
        if url.host == "accounts.zoho.com":  # a second Zoho account, on the US data center
            if path == "/oauth/v2/token" and q.get("grant_type") == "authorization_code":
                if q.get("code") != "us-code":
                    return httpx.Response(200, json={"error": "invalid_code"})
                return httpx.Response(200, json={"access_token": "at-us", "refresh_token": "rt-us", "expires_in": 3600,
                                                 "api_domain": "https://www.zohoapis.com"})
            if path == "/oauth/v2/token" and q.get("grant_type") == "refresh_token":
                return httpx.Response(200, json={"access_token": "at-us2", "expires_in": 3600})
            return httpx.Response(200, json={"status": "success"})
        if url.host == "www.zohoapis.com":
            assert req.headers["authorization"].startswith("Zoho-oauthtoken at-us")
            if path.endswith("/organizations"):
                return ok(organizations=[{"organization_id": "800001", "name": "US Books Co"}])
            assert q.get("organization_id") == "800001"
            return ok(chartofaccounts=[], bankaccounts=[], contacts=[], page_context={"has_more_page": False})
        if url.host == "accounts.zoho.in":
            if path == "/oauth/v2/token" and q.get("grant_type") == "authorization_code":
                if q.get("code") != "good-code" or q.get("client_secret") != "s3cret":
                    return httpx.Response(200, json={"error": "invalid_code"})
                return httpx.Response(200, json={"access_token": "at-1", "refresh_token": "rt-1", "expires_in": 3600,
                                                 "api_domain": "https://www.zohoapis.in"})
            if path == "/oauth/v2/token" and q.get("grant_type") == "refresh_token":
                self.refreshes += 1
                return httpx.Response(200, json={"access_token": f"at-r{self.refreshes}", "expires_in": 3600})
            if path == "/oauth/v2/token/revoke":
                return httpx.Response(200, json={"status": "success"})
            return httpx.Response(404, json={"error": "nope"})
        assert url.host == "www.zohoapis.in", url
        assert req.headers["authorization"].startswith("Zoho-oauthtoken ")
        p = path.removeprefix("/books/v3")
        if p in self.fail_once_401:
            self.fail_once_401.discard(p)
            return httpx.Response(401, json={"code": 57, "message": "You are not authorized to perform this operation"})
        if p == "/organizations":
            return ok(organizations=[{"organization_id": ZORG, "name": "Zoho Test Co", "gst_no": BUYER},
                                     {"organization_id": "60011079555", "name": "Horizon Tech Trading LLP"},
                                     {"organization_id": "900002", "name": "Another Client Pvt Ltd", "gst_no": "27AAJCA1234B1Z9"}])
        assert q.get("organization_id") == ZORG, (p, q)
        if req.method == "GET":
            return self.get(p, q)
        return self.post(p, q, body)

    def get(self, p, q):
        page = int(q.get("page", 1))
        if p == "/chartofaccounts":
            rows = [acc("B1", "HDFC Bank", "bank"), acc("A1", "Bank Fees and Charges", "expense"), acc("A2", "Interest Income", "other_income"),
                    acc("A3", "IT and Internet Expenses", "expense"), acc("A4", "Staff Welfare", "expense"), acc("A5", "Petty Cash", "cash"),
                    acc("A6", "Rent Expense", "expense"), acc("A7", "Sales", "income")]
            rows += [acc(i, name, "other_current_asset") for i, name in self.itc_ledgers]
            rows += [acc(b["account_id"], b["account_name"], "bank") for b in self.extra_banks] + self.extra_accounts
            # short pages, each called the last, as Zoho does for some organizations: read until an empty one
            cut = [rows[:4], rows[4:6], rows[6:]]
            return ok(chartofaccounts=cut[page - 1] if page <= 3 else [], page_context={"has_more_page": False})
        if p == "/chartofaccounts/transactions":  # some organizations get an empty body here (Neuron, Dec-2026)
            return httpx.Response(200, content=b"", headers={"content-type": "application/json"})
        if p == "/reports/accounttransaction" and self.report_down:
            return httpx.Response(200, content=b"", headers={"content-type": "application/json"})
        if p == "/reports/accounttransaction":  # every account, whatever account_id says; two pages
            assert q.get("filter_by") == "TransactionDate.CustomDate" and q.get("from_date") and q.get("to_date")
            rows = [{"date": x["transaction_date"], "account_id": i, "account_name": name, "transaction_type": x["transaction_type"],
                     "entity_number": x.get("entry_number", ""), "transaction_id": x.get("transaction_id", ""), "description": x.get("description", ""),
                     "debit": x.get("debit_amount", 0), "credit": x.get("credit_amount", 0)}
                    for (i, name), xs in self.itc_ledgers.items() for x in xs]
            if self.ledger_rows is not None:
                rows = [x for x in self.ledger_rows if q["from_date"] <= x["date"] <= q["to_date"]]
                return ok(account_transactions=[{"account_transactions": rows}], page_context={"has_more_page": False})
            rows.append({"date": "2025-10-01", "account_id": "A6", "account_name": "Rent Expense", "transaction_type": "bill", "debit": 50000})
            half = len(rows) // 2
            return ok(account_transactions=[{"account_transactions": rows[:half] if page == 1 else rows[half:]}],
                      page_context={"has_more_page": page == 1})
        if p == "/bankaccounts":
            return ok(bankaccounts=[{"account_id": "B1", "account_name": "HDFC Bank", "account_type": "bank", "is_active": True,
                                     "uncategorized_transactions": 3, "balance": 100000},
                                    *[{**b, "is_active": True, "uncategorized_transactions": len(self.uncat.get(b["account_id"], [])), "balance": 0}
                                      for b in self.extra_banks]], page_context={"has_more_page": False})
        if p == "/contacts" and q.get("contact_type") == "customer":
            if self.endless_customers:
                return ok(contacts=[{"contact_id": f"W{page}", "contact_name": f"Walk-in {page}", "status": "active"}],
                          page_context={"has_more_page": True})
            return ok(contacts=[{"contact_id": "C1", "contact_name": "Acme Trading Pvt Ltd", "gst_no": "27AABCA4321K1ZW", "status": "active",
                                 "gst_treatment": "business_gst"}, *self.customers], page_context={"has_more_page": False})
        if p == "/contacts":
            assert q.get("contact_type") == "vendor"
            return ok(contacts=[{"contact_id": "V1", "contact_name": "Cloud Hosting Co", "gst_no": "27AAJCA1234B1Z9", "status": "active",
                                 "gst_treatment": "business_gst"},
                                {"contact_id": "V2", "contact_name": "Shree Rentals", "status": "active", "gst_treatment": "business_none"},
                                *self.contacts], page_context={"has_more_page": False})
        if p == "/banktransactions" and q.get("filter_by") == "Status.All":  # what was booked before (Banking history)
            return ok(banktransactions=self.booked.get(q.get("account_id"), []), page_context={"has_more_page": False})
        if p == "/banktransactions" and q.get("account_id") != "B1":
            assert q.get("filter_by") == "Status.Uncategorized"
            return ok(banktransactions=self.uncat.get(q.get("account_id"), []), page_context={"has_more_page": False})
        if p == "/banktransactions":
            assert q.get("account_id") == "B1" and q.get("filter_by") == "Status.Uncategorized"
            return ok(banktransactions=self.uncat.get("B1", []) + [
                # Zoho books from the bank's side: a deposit is a debit, a withdrawal a credit
                {"transaction_id": "T1", "date": "2026-10-05", "amount": 11800, "debit_or_credit": "debit",
                 "description": "NEFT CR-HDFC0000123-ACME TRADING PVT LTD-HORIZON-N1234567890 INV-101"},
                {"transaction_id": "T2", "date": "2026-10-08", "amount": 17.70, "debit_or_credit": "credit", "transaction_type": "withdrawal",
                 "description": "SMS CHARGES FOR SEP 2026"},
                {"transaction_id": "T3", "date": "2026-10-10", "amount": 412, "debit_or_credit": "debit", "transaction_type": "deposit",
                 "description": "CREDIT INTEREST CAPITALISED"}], page_context={"has_more_page": False})
        kinds = {"/bills": "bill", "/invoices": "invoice", "/expenses": "expense", "/creditnotes": "creditnote", "/vendorcredits": "vendorcredit"}
        keys = {"vendorcredit": ("vendor_credits", "vendor_credit")}
        if self.books is not None and p in kinds and q.get("date_start"):
            k = kinds[p]
            rows = [{kk: v for kk, v in d.items() if kk not in ("line_items", "payments", "notes")} for d in self.books.get(k, {}).values()
                    if q["date_start"] <= d["date"] <= q["date_end"]]
            return ok(**{keys.get(k, (p[1:],))[0]: rows}, page_context={"has_more_page": False})
        if self.books is not None and p.count("/") == 2 and "/" + p.split("/")[1] in kinds:
            k, i = kinds["/" + p.split("/")[1]], p.split("/")[2]
            if i in self.books.get(k, {}):
                return ok(**{keys.get(k, (None, k))[1]: self.books[k][i]})
        if p == "/invoices":
            inv = {"invoice_id": "I1", "invoice_number": "INV-101", "customer_name": "Acme Trading Pvt Ltd", "customer_id": "C1",
                   "date": "2026-09-28", "total": 11800, "balance": 11800}
            paid = {"invoice_id": "I0", "invoice_number": "INV-099", "customer_name": "Paid", "customer_id": "C9", "date": "2026-09-01",
                    "total": 500, "balance": 0}
            # the same invoice under two filters is read once
            rows = [inv, paid, *self.more_invoices] if q.get("filter_by") in ("Status.Unpaid", "Status.OverDue") else [] if q.get("filter_by") else self.zinvoices
            return ok(invoices=rows, page_context={"has_more_page": False})
        if p == "/bills":
            rows = [b for b in self.zbills if not q.get("vendor_id") or b["vendor_id"] == q["vendor_id"]]
            if q.get("sort_order") == "D":
                rows = sorted(rows, key=lambda b: b["date"], reverse=True)
            return ok(bills=rows, page_context={"has_more_page": False})
        if p.startswith("/bills/"):
            bl = next((b for b in self.zbills if b["bill_id"] == p.split("/")[2]), None)
            return ok(bill=bl) if bl else httpx.Response(404, json={"code": 1002, "message": "Bill does not exist"})
        if p == "/expenses":
            return ok(expenses=self.expenses, page_context={"has_more_page": False})
        if p == "/settings/taxes" and q.get("is_tds_request") == "true":
            return ok(taxes=self.tds, page_context={"has_more_page": False})
        if p == "/settings/taxes":
            return ok(taxes=[{"tax_id": "TG18", "tax_name": "GST18", "tax_percentage": 18, "tax_type": "tax_group"},
                             {"tax_id": "TG5", "tax_name": "GST5", "tax_percentage": 5, "tax_type": "tax_group"},
                             {"tax_id": "TI18", "tax_name": "IGST18", "tax_percentage": 18.0, "tax_type": "tax", "tax_specific_type": "igst"},
                             {"tax_id": "TC9", "tax_name": "CGST9", "tax_percentage": 9, "tax_type": "tax", "tax_specific_type": "cgst"}],
                      page_context={"has_more_page": False})
        return httpx.Response(404, json={"code": 5, "message": f"Invalid URL {p}"})

    def post(self, p, q, body):
        if p.endswith("/categorize/customerpayments"):
            return ok(message="The payment has been recorded", customerpayment={"payment_id": "P1"})
        if p.endswith("/categorize/expenses"):
            return ok(message="The expense has been recorded", expense={"expense_id": "E1"})
        if p.endswith("/categorize"):
            return ok(message="The transaction has been categorized", banktransaction={"transaction_id": "T3"})
        if p == "/bills":
            if body.get("bill_number") == "FAIL-1":
                return httpx.Response(400, json={"code": 1000, "message": "IGST cannot be applied as this is an intrastate transaction"})
            bid = f"BL{len(self.zbills) + 1}"
            self.zbills.append({"bill_id": bid, "bill_number": body["bill_number"], "vendor_id": body["vendor_id"],
                                "vendor_name": {"V1": "Cloud Hosting Co", "V2": "Shree Rentals"}.get(body["vendor_id"]), "date": body["date"],
                                "status": "open", "total": 0, "line_items": body.get("line_items")})
            return ok(message="The bill has been created", bill={"bill_id": bid})
        if p == "/expenses":
            return ok(message="The expense has been recorded", expense={"expense_id": "EX1"})
        if p == "/contacts" and body["contact_type"] == "customer":
            c = {"contact_id": f"CN{len(self.customers) + 1}", "status": "active", **body}
            self.customers.append(c)
            return ok(message="The contact has been added", contact=c)
        if p == "/invoices":
            assert (q.get("ignore_auto_number_generation") == "true") == ("invoice_number" in body)  # our own invoice numbers are kept
            iid = f"SI{len(self.zinvoices) + 1}"
            self.zinvoices.append({"invoice_id": iid, "invoice_number": body.get("invoice_number") or f"SBFA-{len(self.zinvoices):03d}", "customer_id": body["customer_id"],
                                   "date": body["date"], "status": "sent", "total": 0})
            return ok(message="The invoice has been created", invoice={"invoice_id": iid, "invoice_number": self.zinvoices[-1]["invoice_number"]})
        if p == "/contacts":
            assert body["contact_type"] == "vendor"
            c = {"contact_id": f"VN{len(self.contacts) + 1}", "status": "active", **body}
            self.contacts.append(c)
            return ok(message="The contact has been added", contact=c)
        if p.endswith("/attachment") or p.endswith("/receipt"):
            return ok(message="The attachment has been added")
        if p.startswith("/invoices/") and p.endswith("/status/sent"):
            return ok(message="Invoice status has been changed to Sent.")
        return httpx.Response(404, json={"code": 5, "message": f"Invalid URL {p}"})

    def posts(self, contains: str):
        return [c for c in self.calls if c[0] == "POST" and contains in c[1]]


def ok(**kw):
    return httpx.Response(200, json={"code": 0, "message": "success", **kw})


def acc(i, name, t):
    return {"account_id": i, "account_name": name, "account_type": t, "is_active": True}


@pytest.fixture(scope="module")
def zoho():
    fake = FakeZoho()
    zc.TRANSPORT = httpx.MockTransport(fake)
    yield fake
    zc.TRANSPORT = None


@pytest.fixture(scope="module")
def c():
    return TestClient(app)


def login(c, email):
    r = c.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _bearer(k):
    return {"Authorization": f"Bearer {k}"}


@pytest.fixture(scope="module")
def admin(c):
    return login(c, "admin@sreshta.local")


@pytest.fixture(scope="module")
def staff(c):
    return login(c, "staff@sreshta.local")


@pytest.fixture(scope="module")
def org(c, admin):
    # a company created in the app by hand, with no Zoho id yet
    cid = c.post("/api/admin/clients", headers=admin, json={"name": "Test Co (app)", "gstin": BUYER, "state": "Karnataka"}).json()["id"]
    oid = c.post(f"/api/admin/clients/{cid}/orgs", headers=admin, json={"name": "Test Co books"}).json()["id"]
    sid = next(u["id"] for u in c.get("/api/admin/users", headers=admin).json() if u["email"] == "staff@sreshta.local")
    perms = [f"{m}:{a}" for m in ("banking", "bills") for a in ("view", "prepare")]
    assert c.put(f"/api/admin/users/{sid}/grants", headers=admin, json={"client_id": cid, "permissions": perms}).status_code == 200
    return {"client": cid, "org": oid}


def test_app_settings_and_connect(c, admin, staff, org, zoho):
    o = org["org"]
    assert c.post("/api/admin/zoho/connect", headers=admin).status_code == 400  # no API client yet
    assert c.put("/api/admin/zoho-app", headers=staff, json={"client_id": "x", "client_secret": "y"}).status_code == 403
    assert c.put("/api/admin/zoho-app", headers=admin, json={"client_id": "1000.TEST"}).status_code == 400  # secret needed first time
    assert c.put("/api/admin/zoho-app", headers=admin, json={"data_center": "in", "client_id": "1000.TEST", "client_secret": "s3cret"}).status_code == 200
    a = c.get("/api/admin/zoho-app", headers=admin).json()
    assert a["has_secret"] and "client_secret" not in a and a["redirect_uri"].endswith("/api/zoho/callback")
    # only a firm admin signs in
    assert c.post("/api/admin/zoho/connect", headers=staff).status_code == 403
    url = c.post("/api/admin/zoho/connect", headers=admin).json()["url"]
    u = urlparse(url)
    qs = {k: v[0] for k, v in parse_qs(u.query).items()}
    assert u.netloc == "accounts.zoho.in" and qs["client_id"] == "1000.TEST" and qs["access_type"] == "offline"
    assert "ZohoBooks.bills.CREATE" in qs["scope"] and "ZohoBooks.fullaccess.all" not in qs["scope"]

    # a forged state is refused; a bad code leaves no sign-in behind
    r = c.get("/api/zoho/callback", params={"code": "good-code", "state": "forged"}, follow_redirects=False)
    assert r.status_code == 303 and "zoho=error" in r.headers["location"]
    r = c.get("/api/zoho/callback", params={"code": "bad", "state": qs["state"], "accounts-server": "https://accounts.zoho.in"},
              follow_redirects=False)
    assert "zoho=error" in r.headers["location"] and "expired" in r.headers["location"]
    assert c.get("/api/admin/zoho", headers=admin).json()["login"] is None
    # an accounts server that isn't Zoho's is never called
    r = c.get("/api/zoho/callback", params={"code": "good-code", "state": qs["state"], "accounts-server": "https://evil.example"},
              follow_redirects=False)
    assert "zoho=connected" in r.headers["location"] and "n=3" in r.headers["location"]
    assert not any("evil" in str(x) for x in zoho.calls)

    # one sign-in lists every Zoho organization; nothing is linked or created on its own, matches are only suggested
    ov = c.get("/api/admin/zoho", headers=admin).json()
    assert "refresh_token" not in json.dumps(ov)
    zs = {z["organization_id"]: z for z in ov["organizations"]}
    assert set(zs) == {ZORG, "60011079555", "900002"}
    assert all(z["linked"] is None for z in zs.values())
    horizon = next(x for x in ov["app_orgs"] if x["client_name"] == "Horizon Tech Trading LLP")
    assert zs["60011079555"]["suggested_org_id"] == horizon["org_id"]  # same Zoho org id
    assert zs[ZORG]["suggested_org_id"] == o  # same GSTIN
    assert zs["900002"]["suggested_org_id"] is None
    n_clients = len(c.get("/api/admin/clients", headers=admin).json())
    assert c.get(f"/api/orgs/{o}/zoho", headers=staff).json()["status"] == "not_linked"
    # staff can't link
    assert c.post("/api/admin/zoho/links", headers=staff, json={"zoho_org_id": ZORG, "org_id": o}).status_code == 403
    # link a Zoho company to a company made in the app
    r = c.post("/api/admin/zoho/links", headers=admin, json={"zoho_org_id": ZORG, "org_id": o})
    assert r.status_code == 200, r.text
    assert {z["organization_id"]: z for z in r.json()["organizations"]}[ZORG]["linked"]["org_id"] == o
    # one Zoho company per app company, both ways; a company is never created from Zoho
    assert c.post("/api/admin/zoho/links", headers=admin, json={"zoho_org_id": ZORG, "org_id": horizon["org_id"]}).status_code == 409
    assert c.post("/api/admin/zoho/links", headers=admin, json={"zoho_org_id": "900002", "org_id": o}).status_code == 409
    assert c.post("/api/admin/zoho/links", headers=admin, json={"zoho_org_id": "999", "org_id": o}).status_code == 400
    assert len(c.get("/api/admin/clients", headers=admin).json()) == n_clients
    # the admin may choose to add a Zoho company as a new client
    r = c.post("/api/admin/zoho/links", headers=admin, json={"zoho_org_id": "900002", "new_client": True})
    assert r.status_code == 200, r.text
    new = {z["organization_id"]: z for z in r.json()["organizations"]}["900002"]["linked"]
    cl = next(x for x in c.get("/api/admin/clients", headers=admin).json() if x["id"] == new["client_id"])
    assert (cl["name"], cl["gstin"], cl["pan"], cl["orgs"][0]["external_org_id"]) == ("Another Client Pvt Ltd", "27AAJCA1234B1Z9", "AAJCA1234B", "900002")
    assert c.post("/api/admin/zoho/links", headers=admin, json={"zoho_org_id": "900002", "new_client": True}).status_code == 409
    # unlinking and re-linking
    ov = c.delete(f"/api/admin/zoho/links/{o}", headers=admin).json()
    assert {z["organization_id"]: z for z in ov["organizations"]}[ZORG]["linked"] is None
    assert c.post("/api/admin/zoho/links", headers=admin, json={"zoho_org_id": ZORG, "org_id": o}).status_code == 200
    # the list can be read again from Zoho
    assert len(c.post("/api/admin/zoho/organizations/refresh", headers=admin).json()["organizations"]) == 3
    st = c.get(f"/api/orgs/{o}/zoho", headers=staff).json()
    assert (st["status"], st["zoho_org_id"], st["zoho_org_name"]) == ("connected", ZORG, "Zoho Test Co")
    acts = {e["action"] for e in c.get("/api/audit", headers=admin, params={"limit": 300}).json()["events"]}
    assert {"zoho.connect", "zoho.link", "zoho.unlink", "client.create"} <= acts


def test_connect_zoho_and_tally_companies(c, admin, staff, org, zoho):
    """Connect: a company is on Zoho (linked) or on Tally; one that is on neither can be linked straight to Zoho."""
    cid = c.post("/api/admin/clients", headers=admin, json={"name": "Tally Traders"}).json()["id"]
    ov = c.get("/api/admin/zoho", headers=admin).json()
    assert cid in {x["client_id"] for x in ov["app_orgs"] if not x["zoho_org_id"]}
    # set as Tally: it leaves the Zoho dropdowns
    tid = c.post(f"/api/admin/clients/{cid}/orgs", headers=admin, json={"name": "TALLY TRADERS FY", "provider": "tally"}).json()["id"]
    ov = c.get("/api/admin/zoho", headers=admin).json()
    assert tid not in {x["org_id"] for x in ov["app_orgs"]} and cid not in {x["client_id"] for x in ov["app_clients_without_org"]}
    assert c.put(f"/api/admin/orgs/{tid}/books", headers=staff, json={"name": "x"}).status_code == 403
    assert c.put(f"/api/admin/orgs/{tid}/books", headers=admin, json={"provider": "sap"}).status_code == 400
    assert c.put(f"/api/admin/orgs/{tid}/books", headers=admin, json={"name": "Tally Traders 2025-26"}).status_code == 200
    cl = next(x for x in c.get("/api/admin/clients", headers=admin).json() if x["id"] == cid)
    assert (cl["orgs"][0]["name"], cl["orgs"][0]["provider"], cl["orgs"][0]["zoho_linked"]) == ("Tally Traders 2025-26", "tally", False)
    # a Tally company can't be linked to Zoho until it is moved back
    c.delete(f"/api/admin/zoho/links/{next(x['org_id'] for x in ov['app_orgs'] if x['zoho_org_id'] == '900002')}", headers=admin)
    assert c.post("/api/admin/zoho/links", headers=admin, json={"zoho_org_id": "900002", "org_id": tid}).status_code == 409
    # a linked company can't be set as Tally
    assert c.put(f"/api/admin/orgs/{org['org']}/books", headers=admin, json={"provider": "tally"}).status_code == 409
    # a client without Zoho or Tally is linked straight to a Zoho organization
    nid = c.post("/api/admin/clients", headers=admin, json={"name": "Fresh Co"}).json()["id"]
    r = c.post("/api/admin/zoho/links", headers=admin, json={"zoho_org_id": "900002", "client_id": nid})
    assert r.status_code == 200, r.text
    linked = {z["organization_id"]: z for z in r.json()["organizations"]}["900002"]["linked"]
    assert linked["client_id"] == nid
    fresh = next(x for x in c.get("/api/admin/clients", headers=admin).json() if x["id"] == nid)
    assert len(fresh["orgs"]) == 1  # the one made with the client, not a second
    assert (fresh["orgs"][0]["provider"], fresh["orgs"][0]["external_org_id"], fresh["orgs"][0]["zoho_linked"]) == ("zoho", "900002", True)
    assert c.post("/api/admin/zoho/links", headers=admin, json={"zoho_org_id": "900002", "client_id": cid}).status_code == 409
    # back to Zoho
    assert c.put(f"/api/admin/orgs/{tid}/books", headers=admin, json={"provider": "zoho"}).status_code == 200
    assert "org.books" in {e["action"] for e in c.get("/api/audit", headers=admin, params={"limit": 300}).json()["events"]}


def test_sync_masters(c, admin, staff, org, zoho):
    o = org["org"]
    r = c.post(f"/api/orgs/{o}/zoho/sync", headers=staff)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["accounts"]["accounts"] == 8 and out["accounts"]["added"] == 8  # both pages
    assert zoho.refreshes == 1  # the 401 refreshed the token once
    assert out["bank_accounts"]["added"] == 1 and out["vendors"]["vendors"] == 2 and out["vendors"]["with_gstin"] == 1
    ledgers = {a["name"]: a for a in c.get(f"/api/admin/orgs/{o}/ledger-accounts", headers=admin).json()}
    assert ledgers["Interest Income"]["account_type"] == "Other Income"
    deps = {d["name"]: d for d in c.get(f"/api/admin/orgs/{o}/deposit-accounts", headers=admin).json()}
    assert deps["HDFC Bank"]["external_account_id"] == "B1"
    vs = {v["name"]: v for v in c.get(f"/api/orgs/{o}/vendors", headers=admin).json()}
    assert vs["Cloud Hosting Co"]["gstin"] == "27AAJCA1234B1Z9"
    # syncing again adds nothing
    again = c.post(f"/api/orgs/{o}/zoho/sync", headers=admin).json()
    assert again["accounts"]["added"] == 0 and again["bank_accounts"]["added"] == 0 and again["vendors"]["added"] == 0
    banks = c.get(f"/api/orgs/{o}/zoho/bank-accounts", headers=admin).json()
    assert banks == [{"zoho_account_id": "B1", "name": "HDFC Bank", "account_type": "bank", "uncategorized": 3, "balance": 100000,
                      "bank_account_id": deps["HDFC Bank"]["id"]}]
    # Petty Cash (a cash account) becomes a Paid Through choice once the admin adds it; it then carries its Zoho id
    assert c.post(f"/api/admin/orgs/{o}/deposit-accounts", headers=admin, json={"name": "Petty Cash"}).status_code == 200
    c.post(f"/api/orgs/{o}/zoho/sync", headers=admin)
    deps = {d["name"]: d for d in c.get(f"/api/admin/orgs/{o}/deposit-accounts", headers=admin).json()}
    assert deps["Petty Cash"]["external_account_id"] == "A5"


def test_sync_skips_a_customer_list_too_big_to_read(c, admin, org, zoho):
    """A POS org's walk-in customers must not stop the bank accounts and ledgers from syncing."""
    o = org["org"]
    zoho.endless_customers = True
    try:
        r = c.post(f"/api/orgs/{o}/zoho/sync", headers=admin)
    finally:
        zoho.endless_customers = False
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["customers"]["skipped"] and "not read" in out["customers"]["note"]
    assert out["bank_accounts"]["bank_accounts"] == 1 and out["accounts"]["accounts"] == 8
    deps = {d["name"]: d for d in c.get(f"/api/admin/orgs/{o}/deposit-accounts", headers=admin).json()}
    assert deps["HDFC Bank"]["external_account_id"] == "B1"


def wait(c, h, url):
    for _ in range(600):
        s = c.get(url, headers=h).json()
        if s["status"] in ("ready", "failed", "partial"):
            return s
        time.sleep(0.1)
    raise AssertionError("did not finish")


def test_banking_from_zoho_and_post(c, admin, staff, org, zoho):
    o, cid = org["org"], org["client"]
    bank = c.get(f"/api/orgs/{o}/zoho/bank-accounts", headers=admin).json()[0]["bank_account_id"]
    r = c.post(f"/api/clients/{cid}/bank-sessions/zoho", headers=admin, json={"org_id": o, "bank_account_id": bank})
    assert r.status_code == 200, r.text
    s = wait(c, admin, f"/api/bank-sessions/{r.json()['id']}")
    assert s["status"] == "ready", s
    sid = s["id"]
    assert s["stats"]["load"] == {"lines": 3, "credits": 2, "debits": 1, "open_invoices": 1, "open_bills": 0, "source": "zoho", "directions": 2}
    rv = c.get(f"/api/bank-sessions/{sid}/review", headers=admin).json()
    assert [m["items"][0]["number"] for m in rv["matches"]] == ["INV-101"]
    lines = {l["narration"][:6]: l for l in rv["lines"]}
    ledgers = {a["name"]: a["id"] for a in c.get(f"/api/admin/orgs/{o}/ledger-accounts", headers=admin).json()}
    assert lines["SMS CH"]["account_id"] == ledgers["Bank Fees and Charges"]
    assert lines["CREDIT"]["category"] == "other_income" and lines["CREDIT"]["account_id"] == ledgers["Interest Income"]

    # nothing approved yet: nothing ready
    pv = c.get(f"/api/bank-sessions/{sid}/zoho-preview", headers=admin).json()
    assert pv["ready"] == 0
    assert c.post(f"/api/bank-matches/{rv['matches'][0]['id']}/accept", headers=admin).status_code == 200
    for l in lines.values():
        assert c.post(f"/api/bank-lines/{l['id']}/approve", headers=admin).status_code == 200
    pv = c.get(f"/api/bank-sessions/{sid}/zoho-preview", headers=admin).json()
    by = {i["ref"].split(":")[0] + ":" + i["action"]: i for i in pv["items"]}
    assert pv["ready"] == 3 and set(by) == {"match:customerpayments", "line:expense", "line:other_income"}

    # staff can't post
    assert c.post(f"/api/bank-sessions/{sid}/zoho-post", headers=staff, json={"refs": [by["match:customerpayments"]["ref"]]}).status_code == 403
    # one first
    r = c.post(f"/api/bank-sessions/{sid}/zoho-post", headers=admin, json={"refs": [by["match:customerpayments"]["ref"]]})
    assert r.status_code == 200 and r.json()["posted"] == 1, r.text
    (call,) = zoho.posts("/categorize/customerpayments")
    assert call[1].endswith("/banktransactions/uncategorized/T1/categorize/customerpayments")
    b = call[3]
    assert (b["customer_id"], b["account_id"], b["amount"], b["date"]) == ("C1", "B1", 11800.0, "2026-10-05")
    assert b["invoices"] == [{"invoice_id": "I1", "amount_applied": 11800.0}]
    # never twice, even when asked again
    r = c.post(f"/api/bank-sessions/{sid}/zoho-post", headers=admin, json={"refs": [by["match:customerpayments"]["ref"]]})
    assert r.json()["posted"] == 0 and r.json()["results"][0]["message"] == "Already posted"
    assert len(zoho.posts("/categorize/customerpayments")) == 1
    # a posted match can't be rejected
    assert c.post(f"/api/bank-matches/{rv['matches'][0]['id']}/reject", headers=admin).status_code == 409

    # Zoho unreachable: the post stays "posting" and can't be retried until resolved
    zoho.down = True
    r = c.post(f"/api/bank-sessions/{sid}/zoho-post", headers=admin, json={"refs": [by["line:expense"]["ref"]]})
    assert r.json()["results"][0]["result"] == "unknown"
    zoho.down = False
    r = c.post(f"/api/bank-sessions/{sid}/zoho-post", headers=admin, json={"refs": [by["line:expense"]["ref"]]})
    assert r.json()["posted"] == 0 and not zoho.posts("/categorize/expenses")
    log = c.get(f"/api/orgs/{o}/zoho/posts", headers=admin).json()
    stuck = next(p for p in log if p["status"] == "posting")
    assert c.post(f"/api/zoho-posts/{stuck['id']}/resolve", headers=staff, json={"posted_in_zoho": False}).status_code == 403
    assert c.post(f"/api/zoho-posts/{stuck['id']}/resolve", headers=admin, json={"posted_in_zoho": False}).status_code == 200

    # the rest
    r = c.post(f"/api/bank-sessions/{sid}/zoho-post", headers=admin, json={"refs": [by["line:expense"]["ref"], by["line:other_income"]["ref"]]})
    assert r.json()["posted"] == 2, r.text
    (exp,) = zoho.posts("/categorize/expenses")
    assert exp[1].endswith("/T2/categorize/expenses") and exp[3]["account_id"] == "A1" and exp[3]["paid_through_account_id"] == "B1"
    (oi,) = [x for x in zoho.posts("/categorize") if x[1].endswith("/T3/categorize")]
    assert (oi[3]["transaction_type"], oi[3]["from_account_id"], oi[3]["to_account_id"], oi[3]["amount"]) == ("other_income", "A2", "B1", 412.0)
    # posted lines are frozen
    assert c.post(f"/api/bank-lines/{lines['SMS CH']['id']}/reopen", headers=admin).status_code == 409
    s = c.get(f"/api/bank-sessions/{sid}", headers=admin).json()
    assert s["stats"]["posted"] == 3
    acts = {e["action"] for e in c.get("/api/audit", headers=admin, params={"limit": 300}).json()["events"]}
    assert {"zoho.app_update", "zoho.connect", "zoho.sync", "zoho.post", "zoho.post_resolve"} <= acts


def test_bills_post_with_attachment(c, admin, staff, org, zoho):
    o, cid = org["org"], org["client"]
    files = [("files", ("hosting.csv", SHEET_BILL.encode(), "text/csv")), ("files", ("cafe.csv", CAFE.encode(), "text/csv"))]
    r = c.post(f"/api/clients/{cid}/bill-batches", headers=staff, data={"org_id": str(o), "name": "Oct"}, files=files)
    assert r.status_code == 200, r.text
    b = wait(c, staff, f"/api/bill-batches/{r.json()['id']}")
    assert b["status"] == "ready", b
    rv = c.get(f"/api/bill-batches/{b['id']}/review", headers=staff).json()
    by = {x["filename"]: x for x in rv["bills"]}
    ledgers = {a["name"]: a["id"] for a in c.get(f"/api/admin/orgs/{o}/ledger-accounts", headers=admin).json()}
    deps = {d["name"]: d["id"] for d in c.get(f"/api/admin/orgs/{o}/deposit-accounts", headers=admin).json()}
    keys = ("vendor_id", "account_id", "paid_through_id", "bill_no", "bill_date", "due_date", "inter_state", "lines", "cess", "adjustment",
            "total", "notes", "duplicate_ok")
    h, cafe = by["hosting.csv"], by["cafe.csv"]
    assert h["vendor_id"] and h["inter_state"] is True
    body = {**{k: h[k] for k in keys}, "account_id": ledgers["IT and Internet Expenses"]}
    assert c.put(f"/api/bills/{h['id']}", headers=staff, json=body).json()["problems"] == []
    body = {**{k: cafe[k] for k in keys}, "vendor_id": None, "paid_through_id": deps["Petty Cash"], "account_id": ledgers["Staff Welfare"],
            "bill_no": "7781", "bill_date": "2026-10-05", "inter_state": False, "total": "1050.00", "lines": [{"taxable": "1000.00", "rate": "5"}]}
    assert c.put(f"/api/bills/{cafe['id']}", headers=staff, json=body).json()["problems"] == []

    pv = c.get(f"/api/bill-batches/{b['id']}/zoho-preview", headers=admin).json()
    assert pv["items"] == []  # nothing approved
    for x in (h, cafe):
        assert c.post(f"/api/bills/{x['id']}/approve", headers=admin).status_code == 200
    pv = c.get(f"/api/bill-batches/{b['id']}/zoho-preview", headers=admin).json()
    assert pv["ready"] == 2 and all(i["attach"] for i in pv["items"])
    refs = {i["action"]: i["ref"] for i in pv["items"]}
    assert c.post(f"/api/bill-batches/{b['id']}/zoho-post", headers=staff, json={"refs": [refs["bill"]]}).status_code == 403

    r = c.post(f"/api/bill-batches/{b['id']}/zoho-post", headers=admin, json={"refs": [refs["bill"]]})
    assert r.json()["posted"] == 1 and r.json()["results"][0]["attachment"] == "attached", r.text
    (bill,) = [x for x in zoho.posts("/bills") if x[1].endswith("/bills")]
    bb = bill[3]
    assert (bb["vendor_id"], bb["bill_number"], bb["date"]) == ("V1", "CH-2026-889", "2026-10-03")
    assert bb["line_items"] == [{"account_id": "A3", "description": bb["line_items"][0]["description"], "rate": 2500.0, "quantity": 1,
                                 "tax_id": "TI18"}]
    (att,) = zoho.posts("/bills/BL1/attachment")
    assert b'name="attachment"; filename="hosting.csv"' in att[3]

    r = c.post(f"/api/bill-batches/{b['id']}/zoho-post", headers=admin, json={"refs": list(refs.values())})
    assert r.json()["posted"] == 1  # the bill is not sent again
    (ex,) = [x for x in zoho.posts("/expenses") if x[1] == "/books/v3/expenses"]
    assert (ex[3]["account_id"], ex[3]["paid_through_account_id"], ex[3]["amount"], ex[3]["tax_id"]) == ("A4", "A5", 1050.0, "TG5")
    assert zoho.posts("/expenses/EX1/receipt")
    rv = c.get(f"/api/bill-batches/{b['id']}/review", headers=admin).json()
    assert {x["status"] for x in rv["bills"]} == {"posted"}
    # posted bills are frozen and never go on an import sheet
    assert c.post(f"/api/bills/{h['id']}/reopen", headers=admin).status_code == 409
    assert c.post(f"/api/bills/{h['id']}/skip", headers=admin).status_code == 409
    assert c.post(f"/api/bill-batches/{b['id']}/export", headers=admin, json={"kind": "bills", "format": "csv"}).status_code == 400
    # a bill Zoho already has is set aside when the files are read, not refused at posting
    again = c.post(f"/api/clients/{cid}/bill-batches", headers=staff, data={"org_id": str(o), "name": "Again"},
                   files=[("files", ("hosting copy.csv", SHEET_BILL.encode(), "text/csv"))])
    b2 = wait(c, staff, f"/api/bill-batches/{again.json()['id']}")
    (x,) = c.get(f"/api/bill-batches/{b2['id']}/review", headers=staff).json()["bills"]
    assert x["status"] == "skipped" and any("'s Zoho as bill CH-2026-889" in w and w.startswith("Already in ") for w in x["warnings"]), x
    assert b2["stats"]["in_zoho"] == 1


def test_plain_zoho_errors():
    from app.zoho.post import plain_error

    assert plain_error("A bill with this number has already been created for this vendor. Please check and try again.", None) \
        .startswith("Zoho already has a bill with this number for this vendor")
    assert plain_error("Something else", None) == "Something else"


def test_delete_review_and_gst_checks(c, admin, staff, org, zoho):
    o, cid = org["org"], org["client"]
    rent = "Shree Rentals,,\nBill No,FAIL-1,\nDate,2026-10-07,\nRent October,,\nSub Total,1000.00,\nCGST 9%,90.00,\nSGST 9%,90.00,\nTotal,1180.00,\n"
    files = [("files", ("hosting2.csv", SHEET_BILL.replace("CH-2026-889", "CH-2026-901").encode(), "text/csv")),
             ("files", ("rent.csv", rent.encode(), "text/csv")), ("files", ("junk1.csv", b"nothing,here\n", "text/csv")),
             ("files", ("junk2.csv", b"still,nothing\n", "text/csv"))]
    r = c.post(f"/api/clients/{cid}/bill-batches", headers=staff, data={"org_id": str(o), "name": "Nov"}, files=files)
    b = wait(c, staff, f"/api/bill-batches/{r.json()['id']}")
    rv = c.get(f"/api/bill-batches/{b['id']}/review", headers=staff).json()
    by = {x["filename"]: x for x in rv["bills"]}
    vendors = {v["name"]: v["id"] for v in rv["vendors"]}
    keys = ("vendor_id", "account_id", "paid_through_id", "bill_no", "bill_date", "due_date", "inter_state", "lines", "cess", "adjustment",
            "total", "notes", "duplicate_ok")
    ledgers = {a["name"]: a["id"] for a in c.get(f"/api/admin/orgs/{o}/ledger-accounts", headers=admin).json()}
    body = lambda x, **kw: {**{k: x[k] for k in keys}, **kw}

    # IGST between Maharashtra and Karnataka is right; CGST+SGST is flagged before it reaches Zoho
    h = by["hosting2.csv"]
    assert h["inter_state"] is True
    r = c.put(f"/api/bills/{h['id']}", headers=staff, json=body(h, account_id=ledgers["IT and Internet Expenses"], inter_state=False))
    assert any("different states" in p for p in r.json()["problems"])
    # GST on a bill from a vendor Zoho has as unregistered is flagged too
    rt = by["rent.csv"]
    r = c.put(f"/api/bills/{rt['id']}", headers=staff, json=body(rt, vendor_id=vendors["Shree Rentals"], account_id=ledgers["Rent Expense"],
                                                                   bill_no="FAIL-1", bill_date="2026-10-07", total="1180.00",
                                                                   lines=[{"taxable": "1000.00", "rate": "18"}], inter_state=False))
    assert any("unregistered" in p for p in r.json()["problems"])
    r = c.put(f"/api/bills/{rt['id']}", headers=staff, json=body(rt, vendor_id=vendors["Shree Rentals"], account_id=ledgers["Rent Expense"],
                                                                   bill_no="FAIL-1", bill_date="2026-10-07", total="1000.00",
                                                                   lines=[{"taxable": "1000.00", "rate": "0"}], inter_state=False))
    assert r.json()["problems"] == [], r.json()

    # Zoho refuses it: the error is shown, and the bill can be sent back to review, fixed and posted again
    assert c.post(f"/api/bills/{rt['id']}/approve", headers=admin).status_code == 200
    pv = c.get(f"/api/bill-batches/{b['id']}/zoho-preview", headers=admin).json()
    ref = next(i["ref"] for i in pv["items"] if i["entity_id"] == rt["id"])
    r = c.post(f"/api/bill-batches/{b['id']}/zoho-post", headers=admin, json={"refs": [ref]})
    assert r.json()["failed"] == 1
    item = next(i for i in c.get(f"/api/bill-batches/{b['id']}/zoho-preview", headers=admin).json()["items"] if i["ref"] == ref)
    assert "intrastate" in item["last_error"] and not item["posted"]
    assert c.delete(f"/api/bills/{rt['id']}", headers=staff).status_code == 409  # approved bills are not deleted
    assert c.post(f"/api/bills/{rt['id']}/reopen", headers=admin).json()["status"] == "draft"
    fixed = c.get(f"/api/bill-batches/{b['id']}/review", headers=staff).json()
    rt = next(x for x in fixed["bills"] if x["id"] == rt["id"])
    assert c.put(f"/api/bills/{rt['id']}", headers=staff, json=body(rt, bill_no="RENT-OCT")).json()["problems"] == []
    assert c.post(f"/api/bills/{rt['id']}/approve", headers=admin).status_code == 200
    r = c.post(f"/api/bill-batches/{b['id']}/zoho-post", headers=admin, json={"refs": [ref]})
    assert r.json()["posted"] == 1, r.text
    last = [x for x in zoho.posts("/bills") if x[1].endswith("/bills")][-1][3]
    assert last["bill_number"] == "RENT-OCT" and last["destination_of_supply"] == "KA" and "source_of_supply" not in last
    assert last["line_items"][0]["description"] == "Bill RENT-OCT · Shree Rentals"

    # bills under review are deleted one by one or all at once; their files go too
    assert c.delete(f"/api/bills/{by['junk1.csv']['id']}", headers=staff).status_code == 200
    assert c.post(f"/api/bills/{by['junk2.csv']['id']}/skip", headers=staff).status_code == 200
    r = c.post(f"/api/bill-batches/{b['id']}/delete", headers=staff, json={})
    assert r.json()["deleted"] == 2  # the hosting draft and the skipped junk
    left = c.get(f"/api/bill-batches/{b['id']}/review", headers=staff).json()["bills"]
    assert [x["filename"] for x in left] == ["rent.csv"]
    acts = {e["action"] for e in c.get("/api/audit", headers=admin, params={"limit": 300}).json()["events"]}
    assert "bill.delete" in acts


def gstr2b_json() -> bytes:
    host = "27AAJCA1234B1Z9"
    return json.dumps({"data": {"gstin": BUYER, "rtnprd": "102026", "docdata": {
        "b2b": [
            {"ctin": host, "trdnm": "Cloud Hosting Co", "supprd": "102026", "inv": [
                # already posted to Zoho by the test above
                {"inum": "CH-2026-889", "dt": "03-10-2026", "val": 2950, "pos": "29", "rev": "N", "itcavl": "Y",
                 "items": [{"rt": 18, "txval": 2500, "igst": 450, "cgst": 0, "sgst": 0, "cess": 0}]},
                {"inum": "CH-2026-950", "dt": "20-10-2026", "val": 3540.4, "pos": "29", "rev": "N", "itcavl": "Y",
                 "items": [{"rt": 18, "txval": 2000, "igst": 360, "cgst": 0, "sgst": 0, "cess": 0},
                           {"rt": 18, "txval": 1000, "igst": 180, "cgst": 0, "sgst": 0, "cess": 0}]},
                {"inum": "CH-RCM-1", "dt": "21-10-2026", "val": 1180, "pos": "29", "rev": "Y", "itcavl": "Y",
                 "items": [{"rt": 18, "txval": 1000, "igst": 180, "cgst": 0, "sgst": 0, "cess": 0}]}]},
            {"ctin": "29AAACB2222C1Z5", "trdnm": "Bengaluru Caterers", "supprd": "102026", "inv": [
                {"inum": "BC/77", "dt": "15-10-2026", "val": 1050, "pos": "29", "rev": "N", "itcavl": "N",
                 "items": [{"rt": 5, "txval": 1000, "igst": 0, "cgst": 25, "sgst": 25, "cess": 0}]}]}],
        "cdnr": [{"ctin": host, "trdnm": "Cloud Hosting Co", "supprd": "102026", "nt": [
            {"ntnum": "CN-12", "typ": "C", "dt": "25-10-2026", "val": 590, "pos": "29", "rev": "N", "itcavl": "Y",
             "items": [{"rt": 18, "txval": 500, "igst": 90, "cgst": 0, "sgst": 0, "cess": 0}]}]}]}}}).encode()


def test_bills_from_gstr2b(c, admin, staff, org, zoho):
    o, cid = org["org"], org["client"]
    up = lambda name, data, **kw: c.post(f"/api/clients/{cid}/bill-batches", headers=staff,
                                         data={"org_id": str(o), "name": "2B Oct", "source": "gstr2b", **kw}, files=[("files", (name, data, "application/json"))])
    assert up("bad.json", b"not json").status_code == 400
    assert up("bill.pdf", b"%PDF").status_code == 400
    # a 2B of another GSTIN is refused, naming whose it is
    wrong = up("other_R2B.json", gstr2b_json().replace(BUYER.encode(), b"29AAACO1234K1ZH"))
    assert wrong.status_code == 400 and "29AAACO1234K1ZH" in wrong.json()["detail"] and "Test Co (app)" in wrong.json()["detail"]
    r = up("returns_R2B_102026.json", gstr2b_json())
    assert r.status_code == 200, r.text
    b = wait(c, staff, f"/api/bill-batches/{r.json()['id']}")
    assert b["status"] == "ready" and b["source"] == "gstr2b", b
    st = b["stats"]
    assert st["in_zoho"] == 1 and st["notes_count"] == 1 and st["credit_debit_notes"][0]["no"] == "CN-12"
    assert st["bills"] == 4 and st["skipped"] == 1
    rv = c.get(f"/api/bill-batches/{b['id']}/review", headers=staff).json()
    by = {x["bill_no"]: x for x in rv["bills"]}
    # already in Zoho: set aside, with the Zoho bill named
    old = by["CH-2026-889"]
    assert old["status"] == "skipped" and old["extracted"]["in_zoho"]["bill_number"] == "CH-2026-889"
    # two rows at one rate fold into one line; IGST from the 2B; vendor by GSTIN; round-off carried
    new = by["CH-2026-950"]
    assert new["lines"] == [{"taxable": "3000.00", "rate": "18"}] and new["inter_state"] is True
    assert new["total"] == "3540.40" and new["adjustment"] == "0.40" and new["source"] == "gstr2b"
    assert new["vendor_id"] and new["account_id"] and new["problems"] == [], new["problems"]  # account learned from the earlier bill
    assert c.get(f"/api/bills/{new['id']}/file", headers=staff).status_code == 404
    # reverse charge: the bill is the taxable value; ITC not available is flagged
    rcm = by["CH-RCM-1"]
    assert rcm["reverse_charge"] and rcm["total"] == "1000.00" and any("Reverse charge" in w for w in rcm["warnings"])
    cat = by["BC/77"]
    assert cat["inter_state"] is False and any("ITC is not available" in w for w in cat["warnings"]) and not cat["vendor_id"]

    # the set-aside bill can be brought back
    back = c.post(f"/api/bills/{old["id"]}/reopen", headers=admin).json()
    assert back["status"] == "draft" and back["duplicate_of"]  # and the earlier posted bill is named as the duplicate
    assert c.post(f"/api/bills/{old['id']}/skip", headers=staff).status_code == 200

    ledgers = {a["name"]: a["id"] for a in c.get(f"/api/admin/orgs/{o}/ledger-accounts", headers=admin).json()}
    keys = ("vendor_id", "account_id", "paid_through_id", "bill_no", "bill_date", "due_date", "inter_state", "lines", "cess", "adjustment",
            "total", "notes", "duplicate_ok")
    for x in (new, rcm):
        extra = {"reference_no": "PO-5", "discount": "100", "total": "3422.40"} if x is new else {}  # 100 off before GST: 2900 + 18%
        r = c.put(f"/api/bills/{x['id']}", headers=staff, json={**{k: x[k] for k in keys}, "account_id": ledgers["IT and Internet Expenses"], **extra})
        assert r.json()["problems"] == [], r.json()
        assert c.post(f"/api/bills/{x['id']}/approve", headers=admin).status_code == 200
    pv = c.get(f"/api/bill-batches/{b['id']}/zoho-preview", headers=admin).json()
    assert pv["ready"] == 2 and not any(i["attach"] for i in pv["items"])
    n_att = len(zoho.posts("/attachment"))
    r = c.post(f"/api/bill-batches/{b['id']}/zoho-post", headers=admin, json={"refs": [i["ref"] for i in pv["items"]]})
    assert r.json()["posted"] == 2, r.text
    sent = {x[3]["bill_number"]: x[3] for x in zoho.posts("/bills") if x[1].endswith("/bills")}
    assert sent["CH-2026-950"]["line_items"][0]["tax_id"] == "TI18" and sent["CH-2026-950"]["adjustment"] == 0.4
    assert "is_reverse_charge_applied" not in sent["CH-2026-950"]
    assert (sent["CH-2026-950"]["reference_number"], sent["CH-2026-950"]["discount_type"], sent["CH-2026-950"]["discount"],
            sent["CH-2026-950"]["is_discount_before_tax"]) == ("PO-5", "entity_level", 100.0, True)
    assert sent["CH-RCM-1"]["is_reverse_charge_applied"] is True
    # Zoho keeps an RCM line's GST as reverse_charge_tax_id: no tax is charged to the supplier's balance
    rl = sent["CH-RCM-1"]["line_items"][0]
    assert "tax_id" not in rl and rl["reverse_charge_tax_id"]
    assert len(zoho.posts("/attachment")) == n_att  # no file to attach
    # a second upload of the same 2B finds them in Zoho now
    b2 = wait(c, staff, f"/api/bill-batches/{up('again.json', gstr2b_json()).json()['id']}")
    assert b2["stats"]["in_zoho"] == 3, b2["stats"]

    # a supplier not in Zoho: listed, then created in Zoho on confirm and picked on its bills
    mv = c.get(f"/api/bill-batches/{b2['id']}/missing-vendors", headers=staff).json()
    (m,) = mv["vendors"]
    assert (m["gstin"], m["name"], m["state"], m["gst_treatment"]) == ("29AAACB2222C1Z5", "Bengaluru Caterers", "KA", "business_gst")
    ask = {"vendors": [{"gstin": m["gstin"], "name": "Bengaluru Caterers Pvt Ltd"}]}
    # a sign-in from before vendors could be created is asked to sign in again first
    assert c.get("/api/admin/zoho", headers=admin).json()["login"]["missing_scopes"] == []
    from app.core.db import session_factory, set_tenant
    from app.models import ZohoLogin

    with session_factory()() as db:
        set_tenant(db, None, True)
        lg = db.scalars(select(ZohoLogin)).one()
        keep, lg.scopes = lg.scopes, None
        db.commit()
    assert c.get("/api/admin/zoho", headers=admin).json()["login"]["missing_scopes"] == ["create vendors and customers", "create sales invoices", "read credit notes", "read vendor credits", "read reports (the trial balance)", "create credit notes", "apply credit notes to invoices", "create journals", "update draft invoices", "create vendor credits", "read customer payments"]
    r = c.post(f"/api/bill-batches/{b2['id']}/create-vendors", headers=admin, json=ask)
    assert r.status_code == 409 and "Sign in again" in r.json()["detail"]
    with session_factory()() as db:
        set_tenant(db, None, True)
        db.scalars(select(ZohoLogin)).one().scopes = keep
        db.commit()
    assert c.post(f"/api/bill-batches/{b2['id']}/create-vendors", headers=staff, json=ask).status_code == 403
    # a bill saved before the vendor existed (so marked edited) still takes the vendor once it is created
    bc = next(x for x in c.get(f"/api/bill-batches/{b2['id']}/review", headers=staff).json()["bills"] if x["bill_no"] == "BC/77")
    assert c.put(f"/api/bills/{bc['id']}", headers=staff, json={**{k: bc[k] for k in keys}, "notes": "saved first"}).status_code == 200
    r = c.post(f"/api/bill-batches/{b2['id']}/create-vendors", headers=admin, json=ask).json()
    assert r["created"] == 1 and r["results"][0]["bills"] == 1, r
    (made,) = [x[3] for x in zoho.posts("/contacts")]
    assert made == {"contact_name": "Bengaluru Caterers Pvt Ltd", "company_name": "Bengaluru Caterers Pvt Ltd", "contact_type": "vendor",
                    "gst_treatment": "business_gst", "gst_no": "29AAACB2222C1Z5", "place_of_contact": "KA"}
    rv2 = c.get(f"/api/bill-batches/{b2['id']}/review", headers=staff).json()
    cat2 = next(x for x in rv2["bills"] if x["bill_no"] == "BC/77")
    assert cat2["vendor_id"] == r["results"][0]["vendor_id"]
    assert c.get(f"/api/bill-batches/{b2['id']}/missing-vendors", headers=staff).json()["vendors"] == []
    # never twice: asked again it is found in Zoho, and a name Zoho already has is not created
    r = c.post(f"/api/bill-batches/{b2['id']}/create-vendors", headers=admin,
               json={"vendors": [{"gstin": m["gstin"], "name": "x"}, {"name": "cloud hosting co"}]}).json()
    assert [x["result"] for x in r["results"]] == ["found", "skipped"] and len(zoho.posts("/contacts")) == 1, r


def test_suggestions_catch_up_with_zoho(c, admin, staff, org, zoho):
    """A bill read before its vendor was in the list gets the vendor once it arrives, and the head its Zoho bills used."""
    o, cid = org["org"], org["client"]
    gst = "29AAGCS5555Q1ZF"
    bill = (f"Sunrise Facility Services Pvt Ltd,,\nGSTIN,{gst},\nInvoice No,SF-101,\nInvoice Date,2026-10-30,\n"
            "Description,HSN/SAC,Amount\nOffice rent October,997212,5000.00\nSub Total,5000.00,\nCGST 9%,450.00,\nSGST 9%,450.00,\nTotal,5900.00,\n")
    other = bill.replace("SF-101", "SF-102")
    r = c.post(f"/api/clients/{cid}/bill-batches", headers=staff, data={"org_id": str(o), "name": "Late vendor"},
               files=[("files", ("sf.csv", bill.encode(), "text/csv")), ("files", ("sf2.csv", other.encode(), "text/csv"))])
    b = wait(c, staff, f"/api/bill-batches/{r.json()['id']}")
    rv = c.get(f"/api/bill-batches/{b['id']}/review", headers=staff).json()
    first, second = sorted(rv["bills"], key=lambda x: x["filename"])
    assert first["extracted"]["hsn"] == ["997212"] and first["vendor_id"] is None
    # the HSN/SAC map already proposes the head
    assert first["suggestion"]["account"]["score"] == 75 and "997212" in first["suggestion"]["account"]["reason"], first
    # a person saves the second one without a vendor: later suggestions don't overwrite their choice
    keys = ("vendor_id", "account_id", "paid_through_id", "bill_no", "bill_date", "due_date", "inter_state", "lines", "cess", "adjustment",
            "total", "notes", "duplicate_ok")
    assert c.put(f"/api/bills/{second['id']}", headers=staff, json={**{k: second[k] for k in keys}, "account_id": None}).status_code == 200

    # the vendor is added in Zoho, with an earlier bill booked to Staff Welfare
    zoho.contacts.append({"contact_id": "VS1", "contact_name": "Sunrise Facility Services", "gst_no": gst, "status": "active",
                          "gst_treatment": "business_gst"})
    zoho.zbills.append({"bill_id": "BLS0", "bill_number": "SF-77", "vendor_id": "VS1", "vendor_name": "Sunrise Facility Services",
                        "date": "2026-09-30", "status": "paid", "total": 1, "line_items": [{"account_id": "A4"}]})
    assert c.post(f"/api/orgs/{o}/zoho/sync", headers=staff).status_code == 200
    rv = c.get(f"/api/bill-batches/{b['id']}/review", headers=staff).json()
    first, second = sorted(rv["bills"], key=lambda x: x["filename"])
    ledgers = {a["name"]: a["id"] for a in c.get(f"/api/admin/orgs/{o}/ledger-accounts", headers=admin).json()}
    assert first["vendor_id"] and first["account_id"] == ledgers["Staff Welfare"], first["suggestion"]
    sa = first["suggestion"]["account"]
    assert sa["score"] == 85 and "SF-77" in sa["reason"] and "in Zoho" in sa["reason"]
    # saved by a person before the vendor existed, with no vendor and no Paid Through: the new vendor (same GSTIN) is
    # taken, with the best head suggested now, since nothing the person chose is overwritten
    assert second["vendor_id"] == first["vendor_id"] and second["account_id"] == second["suggestion"]["account"]["id"]
    assert second["suggestion"]["vendor"]["score"] == 95

    # approving teaches the HSN/SAC: the next bill with it gets that head first
    body = {**{k: first[k] for k in keys}, "account_id": ledgers["Rent Expense"]}
    assert c.put(f"/api/bills/{first['id']}", headers=staff, json=body).json()["problems"] == []
    assert c.post(f"/api/bills/{first['id']}/approve", headers=admin).status_code == 200
    third = bill.replace("SF-101", "SF-103").replace(f"GSTIN,{gst}", "GSTIN,29AAHCT7777R1ZZ").replace("Sunrise Facility Services Pvt Ltd", "Tower Estates")
    r = c.post(f"/api/clients/{cid}/bill-batches", headers=staff, data={"org_id": str(o), "name": "Rent"},
               files=[("files", ("tw.csv", third.encode(), "text/csv"))])
    b3 = wait(c, staff, f"/api/bill-batches/{r.json()['id']}")
    (t,) = c.get(f"/api/bill-batches/{b3['id']}/review", headers=staff).json()["bills"]
    assert t["account_id"] == ledgers["Rent Expense"] and t["suggestion"]["account"]["score"] == 88, t["suggestion"]


def test_item_lines_tds_and_wrong_company(c, admin, staff, org, zoho):
    """Every item line comes with its own account; TDS as set up in Zoho; a bill made out to another company is held."""
    o, cid = org["org"], org["client"]
    gst, other_gst, stranger = "29AAFCT4444P1ZN", "29AAACO1234K1ZH", "33AABCU9603R1ZU"
    zoho.tds = [{"tax_id": "TDS10", "tax_name": "Fees for Professional Services", "tax_percentage": 10, "tax_type": "tds_tax",
                 "tax_specific_type": "professional_fees"},
                {"tax_id": "TDS2", "tax_name": "Payment to Contractors (Others)", "tax_percentage": 2, "tax_type": "tds_tax",
                 "tax_specific_type": "contract_payments_other_individual_or_huf"},
                {"tax_id": "TDS1", "tax_name": "Payment to Contractors (Individual/HUF)", "tax_percentage": 1, "tax_type": "tds_tax",
                 "tax_specific_type": "contract_payments_individual_or_huf"}]
    zoho.contacts.append({"contact_id": "VT1", "contact_name": "Talent Hunt Consultants", "gst_no": gst, "status": "active",
                          "gst_treatment": "business_gst", "tds_tax_id": "TDS10"})
    out = c.post(f"/api/orgs/{o}/zoho/sync", headers=staff).json()
    assert out["tds"]["tds"] == 3

    bill = (f"Talent Hunt Consultants Pvt Ltd,,\nGSTIN,{gst},\nBill to GSTIN,{BUYER},\nInvoice No,TH-501,\nInvoice Date,2026-11-02,\n"
            "Description,SAC,Amount\nRecruitment fee - Sales Manager,998512,30000.00\nRecruitment fee - Accountant,998512,20000.00\n"
            "Sub Total,50000.00,\nCGST 9%,4500.00,\nSGST 9%,4500.00,\nTotal,59000.00,\n")
    # a second company of the firm, and a bill made out to it (and one to a GSTIN nobody knows)
    other = c.post("/api/admin/clients", headers=admin, json={"name": "Other Co (app)", "gstin": other_gst, "state": "Karnataka"}).json()["id"]
    other_org = c.post(f"/api/admin/clients/{other}/orgs", headers=admin, json={"name": "Other Co books"}).json()["id"]
    files = [("files", ("th1.csv", bill.encode(), "text/csv")),
             ("files", ("th2.csv", bill.replace(BUYER, other_gst).replace("TH-501", "TH-502").encode(), "text/csv")),
             ("files", ("th3.csv", bill.replace(BUYER, stranger).replace("TH-501", "TH-503").encode(), "text/csv"))]
    r = c.post(f"/api/clients/{cid}/bill-batches", headers=staff, data={"org_id": str(o), "name": "Recruitment"}, files=files)
    b = wait(c, staff, f"/api/bill-batches/{r.json()['id']}")
    rv = c.get(f"/api/bill-batches/{b['id']}/review", headers=admin).json()
    by = {x["filename"]: x for x in rv["bills"]}
    t1, t2, t3 = by["th1.csv"], by["th2.csv"], by["th3.csv"]
    assert [(x["description"], x["hsn"], x["taxable"]) for x in t1["lines"]] == [
        ("Recruitment fee - Sales Manager", "998512", "30000.00"), ("Recruitment fee - Accountant", "998512", "20000.00")]
    assert {t["name"] for t in rv["tds_taxes"]} >= {"Fees for Professional Services"}
    # the vendor's TDS in Zoho is filled in, worked out on the taxable value
    assert t1["tds"]["name"] == "Fees for Professional Services" and t1["tds"]["amount"] == "5000.00" and t1["tds"]["payable"] == "54000.00"
    assert t1["suggestion"]["tds"]["score"] == 88 and t1["company_check"] is None
    # made out to the other company: held, with that company offered first
    assert t2["vendor_gstin"] == gst and t2["company_check"]["buyer_gstin"] == other_gst
    assert t2["company_check"]["client_name"] == "Other Co (app)" and t2["company_check"]["move_to"][0]["org_id"] == other_org
    assert any("made out to GSTIN" in p for p in t2["problems"])
    assert c.post(f"/api/bills/{t2['id']}/approve", headers=admin).status_code == 400
    assert t3["company_check"]["client_name"] is None and any("made out to GSTIN" in p for p in t3["problems"])
    # staff can't move it to a company they have no rights on
    assert c.post(f"/api/bills/{t2['id']}/move", headers=staff, json={"org_id": other_org}).status_code in (403, 404)
    mv = c.post(f"/api/bills/{t2['id']}/move", headers=admin, json={"org_id": other_org}).json()
    assert mv["batch"]["org_id"] == other_org and mv["batch"]["name"] == "Moved from Test Co books"
    assert mv["bill"]["company_check"] is None and mv["bill"]["vendor_id"] is None and any("Moved here" in w for w in mv["bill"]["warnings"])
    assert t2["id"] not in {x["id"] for x in c.get(f"/api/bill-batches/{b['id']}/review", headers=admin).json()["bills"]}
    # the third is kept here on purpose
    kept = c.post(f"/api/bills/{t3['id']}/keep-here", headers=staff).json()
    assert kept["company_check"] is None and not any("made out to GSTIN" in p for p in kept["problems"])

    # each line to its own account
    ledgers = {a["name"]: a["id"] for a in c.get(f"/api/admin/orgs/{o}/ledger-accounts", headers=admin).json()}
    keys = ("vendor_id", "account_id", "paid_through_id", "bill_no", "bill_date", "due_date", "inter_state", "lines", "cess", "adjustment",
            "total", "notes", "duplicate_ok", "tds_tax_id")
    lines = [{**t1["lines"][0], "account_id": ledgers["Staff Welfare"]}, {**t1["lines"][1], "account_id": ledgers["Rent Expense"]}]
    r = c.put(f"/api/bills/{t1['id']}", headers=staff, json={**{k: t1[k] for k in keys}, "account_id": None, "lines": lines}).json()
    assert r["problems"] == [], r["problems"]
    assert [x["account_id"] for x in r["lines"]] == [ledgers["Staff Welfare"], ledgers["Rent Expense"]]
    assert c.post(f"/api/bills/{t1['id']}/approve", headers=admin).status_code == 200
    pv = c.get(f"/api/bill-batches/{b['id']}/zoho-preview", headers=admin).json()
    ref = next(i["ref"] for i in pv["items"] if i["entity_id"] == t1["id"])
    assert c.post(f"/api/bill-batches/{b['id']}/zoho-post", headers=admin, json={"refs": [ref]}).json()["posted"] == 1
    sent = [x[3] for x in zoho.posts("/bills") if x[1].endswith("/bills") and x[3]["bill_number"] == "TH-501"][-1]
    assert sent["tds_tax_id"] == "TDS10"
    assert [(li["account_id"], li["description"], li["rate"], li.get("hsn_or_sac")) for li in sent["line_items"]] == [
        ("A4", "Recruitment fee - Sales Manager", 30000.0, "998512"), ("A6", "Recruitment fee - Accountant", 20000.0, "998512")]

    # learned: the same supplier's lines go to the same accounts, with the TDS used
    again = bill.replace("TH-501", "TH-510")
    r = c.post(f"/api/clients/{cid}/bill-batches", headers=staff, data={"org_id": str(o), "name": "Recruitment 2"},
               files=[("files", ("th10.csv", again.encode(), "text/csv"))])
    b2 = wait(c, staff, f"/api/bill-batches/{r.json()['id']}")
    (n,) = c.get(f"/api/bill-batches/{b2['id']}/review", headers=staff).json()["bills"]
    assert [x["account_id"] for x in n["lines"]] == [ledgers["Staff Welfare"], ledgers["Rent Expense"]]
    assert [x["score"] for x in n["suggestion"]["lines"]] == [93, 93] and n["suggestion"]["tds"]["score"] == 92
    assert n["tds_tax_id"] == t1["tds_tax_id"]
    # the import sheet carries each line and the TDS
    from app.export import zoho_bills as zb
    assert {"HSN/SAC", "TDS Name", "TDS Percentage"} <= set(zb.COLUMNS["bills"])


def test_sales_from_gstr1_and_post(c, admin, staff, org, zoho):
    """GSTR-1 -> invoices; customers by GSTIN from Zoho; missing ones created on confirm; posted keeping our numbers."""
    from tests.test_sales import ACME, MYSORE, NILA, gstr1_json

    o, cid = org["org"], org["client"]
    c.post(f"/api/orgs/{o}/zoho/sync", headers=admin)  # customers come with the masters
    assert [x["name"] for x in c.get(f"/api/orgs/{o}/customers", headers=admin).json()] == ["Acme Trading Pvt Ltd"]
    up = lambda data, name="GSTR1.json": c.post(f"/api/clients/{cid}/sales-batches", headers=admin,
                                                data={"org_id": str(o), "source": "gstr1"}, files=[("files", (name, data, "application/json"))])
    assert c.post(f"/api/clients/{cid}/sales-batches", headers=staff, data={"org_id": str(o), "source": "gstr1"},
                  files=[("files", ("g.json", gstr1_json(), "application/json"))]).status_code == 403  # no sales permission
    assert up(b"{}").status_code == 400
    r = up(gstr1_json())
    assert r.status_code == 200, r.text
    b = wait(c, admin, f"/api/sales-batches/{r.json()['id']}")
    assert b["status"] == "ready" and b["name"] == "GSTR-1 10/2026", b
    st = b["stats"]
    assert st["invoices"] == 5 and st["in_zoho"] == 1 and st["skipped"] == 1
    assert st["b2cs_count"] == 1 and st["notes_count"] == 1 and st["exports_count"] == 1
    rv = c.get(f"/api/sales-batches/{b['id']}/review", headers=admin).json()
    by = {x["invoice_no"]: x for x in rv["invoices"]}
    assert by["S-099"]["status"] == "skipped" and by["S-099"]["extracted"]["in_zoho"]["invoice_number"] == "S-099"
    acme = by["S-101"]
    accounts = {a["id"]: a["name"] for a in rv["accounts"]}
    assert acme["customer_id"] and accounts[acme["account_id"]] == "Sales" and acme["problems"] == [], acme
    assert acme["inter_state"] is True and acme["place_of_supply"] == "27" and acme["lines"] == [{"taxable": "10000.00", "rate": "18"}]
    mysore = by["S-103"]
    assert mysore["inter_state"] is False and mysore["adjustment"] == "0.40" and mysore["customer_id"] is None
    assert by["S-104"]["kind"] == "B2CL" and by["S-102"]["lines"] == [{"taxable": "2000.00", "rate": "18"}]

    # customers not in Zoho: listed by GSTIN; the B2CL invoice has no name or GSTIN, so it isn't
    mc = c.get(f"/api/sales-batches/{b['id']}/missing-customers", headers=admin).json()["customers"]
    assert {(m["gstin"], m["state"], m["gst_treatment"]) for m in mc} == {(NILA, "TN", "business_gst"), (MYSORE, "KA", "business_gst")}
    r = c.post(f"/api/sales-batches/{b['id']}/create-customers", headers=admin,
               json={"customers": [{"gstin": NILA, "name": "Nila Foods Pvt Ltd"}, {"gstin": MYSORE, "name": ""}]}).json()
    assert [x["result"] for x in r["results"]] == ["created", "skipped"] and r["results"][0]["invoices"] == 1, r
    made = [x[3] for x in zoho.posts("/contacts") if x[3]["contact_type"] == "customer"]
    assert made == [{"contact_name": "Nila Foods Pvt Ltd", "company_name": "Nila Foods Pvt Ltd", "contact_type": "customer",
                     "gst_treatment": "business_gst", "gst_no": NILA, "place_of_contact": "TN"}]
    again = c.post(f"/api/sales-batches/{b['id']}/create-customers", headers=admin, json={"customers": [{"gstin": NILA, "name": "x"}]}).json()
    assert again["results"][0]["result"] == "found" and len([x for x in zoho.posts("/contacts") if x[3]["contact_type"] == "customer"]) == 1

    # approve and post: one first, then the rest; each once
    nila = c.get(f"/api/sales-batches/{b['id']}/review", headers=admin).json()
    nila = next(x for x in nila["invoices"] if x["invoice_no"] == "S-102")
    assert nila["customer_id"] and nila["problems"] == [], nila
    assert c.post(f"/api/sales-batches/{b['id']}/approve-ready", headers=admin, json={}).json() == {"approved": 2, "need_fixing": 2}
    pv = c.get(f"/api/sales-batches/{b['id']}/zoho-preview", headers=admin).json()
    assert pv["ready"] == 2, pv
    first = next(i["ref"] for i in pv["items"] if "S-101" in i["label"])
    assert c.post(f"/api/sales-batches/{b['id']}/zoho-post", headers=staff, json={"refs": [first]}).status_code == 403
    assert c.post(f"/api/sales-batches/{b['id']}/zoho-post", headers=admin, json={"refs": [first]}).json()["posted"] == 1
    sent = {x[3]["invoice_number"]: x for x in zoho.posts("/invoices") if "invoice_number" in x[3]}
    assert any(x[1].endswith("/status/sent") for x in zoho.posts("/invoices")), "a posted invoice is marked sent"
    body = sent["S-101"][3]
    assert sent["S-101"][2]["ignore_auto_number_generation"] == "true"
    assert body["customer_id"] == "C1" and body["place_of_supply"] == "MH" and body["date"] == "2026-10-05"
    assert body["line_items"] == [{"account_id": "A7", "name": "Invoice S-101", "description": "Sales · Acme Trading Pvt Ltd", "rate": 10000.0,
                                   "quantity": 1, "tax_id": "TI18"}]
    r = c.post(f"/api/sales-batches/{b['id']}/zoho-post", headers=admin, json={"refs": [i["ref"] for i in pv["items"]]}).json()
    made = [x for x in zoho.posts("/invoices") if "invoice_number" in x[3]]
    marked = [x for x in zoho.posts("/invoices") if x[1].endswith("/status/sent")]
    assert [x["result"] for x in r["results"]] == ["skipped", "posted"] and len(made) == 2 and len(marked) == 2 and r["sent"] == 1, r
    rv = c.get(f"/api/sales-batches/{b['id']}/review", headers=admin).json()
    assert {x["invoice_no"]: x["status"] for x in rv["invoices"]}["S-102"] == "posted"
    assert c.post(f"/api/sales-invoices/{acme['id']}/reopen", headers=admin).status_code == 409
    # the same GSTR-1 again: everything posted is found in Zoho
    b2 = wait(c, admin, f"/api/sales-batches/{up(gstr1_json(), 'again.json').json()['id']}")
    assert b2["stats"]["in_zoho"] == 3, b2["stats"]
    acts = {e["action"] for e in c.get("/api/audit", headers=admin, params={"limit": 300}).json()["events"]}
    assert {"sales.create", "sales.read", "sales_invoice.approve", "zoho.post"} <= acts


def test_invoice_from_a_proposal(c, admin, staff, org, zoho):
    """An accepted proposal -> an invoice to check in Sales -> Zoho, which gives the number."""
    from tests.test_proposals import BANK, LISTS, OPEN, SETUP, URL, send
    from tests.test_proposals import ok as good

    k = _bearer(good(c.post("/api/admin/tracker/key", headers=admin))["key"])
    good(c.put("/api/tracker/lists", headers=k, json=LISTS))
    f = good(c.get(f"{SETUP}/firms", headers=admin))[0]
    good(c.put(f"{SETUP}/firms/{f['id']}", headers=admin, json={**f, "bank": BANK}))
    p = good(c.get(f"{URL}/{good(c.post(URL, headers=admin, json={'entity_id': f['id']}))['id']}", headers=admin))
    one = {"kind": "registration", "scope": [{"name": "", "lines": ["Filing"]}]}
    p["data"] |= {"advance": "half", "client": {**p["data"]["client"], "name": "Acme Trading Private Limited"}, "services": [
        {**one, "ref": "registration:1", "name": "GST Registration", "fee": {"kind": "once", "amount": 5000}},
        {"ref": "recurring:5", "kind": "recurring", "name": "Accounting", "scope": one["scope"], "fee": {"kind": "month", "amount": 8000, "setup": 1000}}]}
    p = good(c.put(f"{URL}/{p['id']}", headers=admin, json={"rev": p["rev"], "data": p["data"]}))
    at = f"{URL}/{p['id']}/invoice"
    assert c.get(at, headers=admin).status_code == 409                       # not accepted yet
    _, key = send(c, admin, p)
    good(c.post(f"{OPEN}/accept", json={"key": key, "version": 1, "choice": {}, "name": "Asha", "agree": True}))
    assert c.get(at, headers=staff).status_code == 403
    s = good(c.get(f"{at}?org_id={org['org']}", headers=admin))
    assert [(x["key"], x["fee"], x["advance"], x["sac"]) for x in s["lines"]] == [("svc:registration:1", "5000", "2500.00", "998231"), ("svc:recurring:5:setup", "1000", "500.00", "998222"), ("svc:recurring:5", "8000", "0.00", "998222")]
    assert s["customer"] == {"name": "Acme Trading Pvt Ltd", "gstin": s["customer"]["gstin"], "place": "27", "found": True}
    body = {"org_id": org["org"], "name": s["customer"]["name"], "gstin": s["customer"]["gstin"], "place": "27", "date": "2026-10-20", "lines": [
        {"key": "svc:registration:1", "name": "GST Registration, advance", "sac": "998231", "amount": "2500"}, {"key": "svc:recurring:5:setup", "name": "Accounting, set-up", "sac": "998222", "amount": "0"}]}
    assert c.post(at, headers=admin, json={**body, "place": ""}).status_code == 422 and c.post(at, headers=admin, json={**body, "org_id": 99999}).status_code == 422
    assert c.post(at, headers=admin, json={**body, "gstin": "29ABC"}).status_code == 422 and c.post(at, headers=admin, json={**body, "lines": []}).status_code == 422
    b = good(c.post(at, headers=admin, json=body))["batch_id"]
    inv = good(c.get(f"/api/sales-batches/{b}/review", headers=admin))["invoices"][0]
    assert inv["customer_id"] and inv["account_id"] and inv["problems"] == [] and inv["total"] == "2950.00" and inv["inter_state"], inv
    assert not [x for x in zoho.posts("/invoices") if x[3] and x[3].get("reference_number") == p["number"]]          # nothing went by itself
    good(c.put(f"/api/sales-invoices/{inv['id']}", headers=admin, json=inv))                   # saving keeps the names
    good(c.post(f"/api/sales-batches/{b}/approve-ready", headers=admin, json={}))
    ref = good(c.get(f"/api/sales-batches/{b}/zoho-preview", headers=admin))["items"][0]["ref"]
    assert good(c.post(f"/api/sales-batches/{b}/zoho-post", headers=admin, json={"refs": [ref]}))["posted"] == 1
    sent = next(x for x in zoho.posts("/invoices") if x[3] and x[3].get("reference_number") == p["number"])
    assert "invoice_number" not in sent[3] and "ignore_auto_number_generation" not in sent[2]
    assert [(x["name"], x["hsn_or_sac"], x["rate"], x["tax_id"]) for x in sent[3]["line_items"]] == [("GST Registration, advance", "998231", 2500.0, "TI18")]
    s = good(c.get(at, headers=admin))                                       # the books are remembered
    assert s["org_id"] == org["org"] and s["lines"][0]["invoiced"] == "2500.00"
    assert [(x["status"], x["number"][:5]) for x in s["invoices"]] == [("posted", "SBFA-")]
    # an advance that belongs to no service comes off the fees, so it is not billed twice
    good(c.post(at, headers=admin, json={**body, "lines": [{"key": "advance", "name": "Advance", "sac": "998231", "amount": "3000"}]}))
    assert [x["invoiced"] for x in good(c.get(at, headers=admin))["lines"]] == ["5000.00", "500.00", "0.00"]


def test_gstr2b_excel(tmp_path):
    import openpyxl

    from app.bills.gstr2b import own_gstin, parse_gstr2b

    wb = openpyxl.Workbook()
    rm = wb.active
    rm.title = "Read me"
    rm.append(["Goods and Services Tax - GSTR-2B"])
    rm.append(["Financial Year", "2026-27"])
    rm.append(["GSTIN", BUYER])
    ws = wb.create_sheet("B2B")
    ws.append(["Taxpayer-wise details of B2B invoices"])
    ws.append(["GSTIN of supplier", "Trade/Legal name", "Invoice details", None, None, None, "Place of supply", "Supply Attract Reverse Charge",
               "Rate (%)", "Taxable Value (₹)", "Tax Amount", None, None, None, "GSTR-1/IFF/GSTR-5 Period", "GSTR-1/IFF/GSTR-5 Filing Date",
               "ITC Availability", "Reason"])
    ws.append([None, None, "Invoice number", "Invoice type", "Invoice Date", "Invoice Value(₹)", None, None, None, None,
               "Integrated Tax(₹)", "Central Tax(₹)", "State/UT Tax(₹)", "Cess(₹)"])
    ws.append(["29AAACB2222C1Z5", "Bengaluru Caterers", "BC/78", "Regular", "16/10/2026", 2360, "Karnataka", "No", 18, 1000, 0, 90, 90, 0,
               "Oct'26", "11/11/2026", "Yes", None])
    ws.append(["29AAACB2222C1Z5", "Bengaluru Caterers", "BC/78", "Regular", "16/10/2026", 2360, "Karnataka", "No", 18, 1000, 0, 90, 90, 0,
               "Oct'26", "11/11/2026", "Yes", None])
    p = tmp_path / "2b.xlsx"
    wb.save(p)
    (d,) = parse_gstr2b(p)
    assert (d.gstin, d.doc_no, str(d.date), d.taxable, d.cgst, d.total) == ("29AAACB2222C1Z5", "BC/78", "2026-10-16", 2000, 180, 2360)
    assert own_gstin(p) == BUYER


def _bk(kind, i, number, d, total, balance, lines, party="V1", **kw):
    key = {"bill": ("bill_id", "bill_number", "vendor_id"), "invoice": ("invoice_id", "invoice_number", "customer_id"),
           "expense": ("expense_id", "reference_number", "vendor_id")}[kind]
    return {key[0]: i, key[1]: number, key[2]: party, "date": d, "total": total, "balance": balance, "status": "open",
            "line_items": lines, "last_modified_time": "2026-01-01T10:00:00+0530", "created_time": d + "T10:00:00+0530", **kw}


def _li(amount, pct=0, hsn="", account="", **kw):
    return {"item_total": amount, "tax_percentage": pct, "tax_id": "T" if pct else "", "hsn_or_sac": hsn, "account_name": account,
            "name": kw.pop("name", account or hsn), "itc_eligibility": "eligible" if pct else "", **kw}


def audit_books():
    it = "IT and Internet Expenses"
    bills = [
        _bk("bill", "AB1", "CH-1", "2025-06-01", 11800, 11800, [_li(10000, 18, "998315", it)]),  # never paid
        _bk("bill", "AB2", "CH-2", "2025-07-01", 11800, 0, [_li(10000, 18, "998315", it)], payments=[{"date": "2025-08-01", "amount": 11800}]),
        _bk("bill", "AB3", "CH-3", "2025-05-01", 11800, 0, [_li(10000, 18, "998315", it)], payments=[{"date": "2025-12-15", "amount": 11800}]),
        _bk("bill", "AB4", "MEAL-1", "2025-09-10", 1180, 0, [_li(1000, 18, "996331", "Staff Welfare")],
            payments=[{"date": "2025-09-10", "amount": 1180}]),
        _bk("bill", "AB5", "CAR-9", "2025-10-01", 1024000, 0, [_li(800000, 28, "870323", "Motor Vehicles")],
            payments=[{"date": "2025-10-01", "amount": 1024000}]),
        _bk("bill", "AB6", "AWS-1", "2025-08-05", 100, 0, [_li(100, 0, "998315", it)], party="V9", currency_code="USD", exchange_rate=85,
            payments=[{"date": "2025-08-05", "amount": 100}]),
        _bk("bill", "AB7", "ZOOM-1", "2025-08-06", 50, 0, [_li(50, 0, "998315", it, reverse_charge_tax_id="R18", reverse_charge_tax_percentage=18)],
            party="V9", currency_code="USD", exchange_rate=85, is_reverse_charge_applied=True, payments=[{"date": "2025-08-06", "amount": 50}]),
        _bk("bill", "AB8", "OLD-1", "2024-12-01", 5900, 5900, [_li(5000, 18, "998315", it)]),  # before the period, still unpaid
        _bk("bill", "AB9", "VOID-1", "2025-06-01", 11800, 11800, [_li(10000, 18)], status="void"),
    ]
    expenses = [
        {"expense_id": "AE1", "reference_number": "GIFT-1", "date": "2025-11-11", "vendor_id": "V1", "account_name": "Gifts to Customers",
         "sub_total": 5000, "tax_percentage": 18, "tax_id": "T", "tax_amount": 900, "total": 5900, "itc_eligibility": "eligible"},
        {"expense_id": "AE2", "reference_number": "FIGMA-1", "date": "2025-12-01", "vendor_id": "V9", "account_name": "Software Subscriptions",
         "sub_total": 20, "total": 20, "currency_code": "USD", "exchange_rate": 85},
    ]
    zero = lambda amount, hsn="998314": [_li(amount, 0, hsn, name="Software development")]  # noqa: E731
    usd = {"currency_code": "USD", "exchange_rate": 85}
    invoices = [
        _bk("invoice", "AI1", "EXP-1", "2024-11-01", 1000, 0, zero(1000), party="C8", **usd, notes="LUT ARN AD290324012345X",
            payments=[{"date": "2025-12-20", "amount": 1000}]),  # received 49 days after the year ended
        _bk("invoice", "AI2", "EXP-2", "2025-06-10", 500, 500, zero(500), party="C8", **usd, notes="Thank you"),
        _bk("invoice", "AI3", "EXP-3", "2025-07-10", 500, 0, zero(500), party="C8", **usd, notes="Supply under LUT ARN AD290325000111A",
            payments=[{"date": "2025-08-01", "amount": 500}]),
        _bk("invoice", "AI4", "EXP-4", "2025-08-10", 500, 0, zero(500), party="C8", **usd, notes="LUT AD290324012345X",
            payments=[{"date": "2025-09-01", "amount": 500}]),
        _bk("invoice", "AI5", "EXP-5", "2025-08-20", 590, 0, [_li(500, 18, "998314")], party="C8", **usd, tax_total=90,
            payments=[{"date": "2025-09-01", "amount": 590}]),  # exported with IGST paid: no LUT needed
        _bk("invoice", "AI6", "EXP-6", "2024-06-01", 300, 300, zero(300), party="C8", **usd, notes="LUT ARN AD290324012345X"),
        _bk("invoice", "AI7", "INV-201", "2025-09-01", 13800, 13800,
            [_li(10000, 18, "8471"), _li(1000, 0, "0401", name="Milk", tax_exemption_code="exempt"), _li(1000, 0, "4901", name="Books")],
            party="C1", tax_total=1800, place_of_supply="MH"),
    ]
    return {"bill": {b["bill_id"]: b for b in bills}, "expense": {e["expense_id"]: e for e in expenses},
            "invoice": {i["invoice_id"]: i for i in invoices}}


def test_gst_audit_from_zoho(c, admin, staff, org, zoho):
    import io

    from openpyxl import load_workbook

    o, cid = org["org"], org["client"]
    zoho.books = audit_books()
    zoho.contacts.append({"contact_id": "V9", "contact_name": "Amazon Web Services Inc", "gst_treatment": "overseas", "currency_code": "USD",
                          "status": "active"})
    zoho.customers.append({"contact_id": "C8", "contact_name": "Globex LLC", "gst_treatment": "overseas", "currency_code": "USD",
                           "status": "active"})
    period = {"org_id": o, "area": "gst", "period_from": "2025-04-01", "period_to": "2026-03-31"}
    # staff without Audit access can't run it; LUT format is checked
    assert c.post(f"/api/clients/{cid}/audit-runs", headers=staff, json=period).status_code == 403
    assert c.put(f"/api/orgs/{o}/audit-settings", headers=admin, json={"luts": [{"fy": "2025-26", "lut": "12345"}]}).status_code == 400
    r = c.put(f"/api/orgs/{o}/audit-settings", headers=admin, json={"luts": [{"fy": "2025-26", "lut": "ad29 0325 000111A"}]})
    assert r.status_code == 200 and r.json()["luts"][0]["lut"] == "AD290325000111A"
    assert c.post(f"/api/clients/{cid}/audit-runs", headers=admin, json={**period, "period_to": "2027-06-30"}).status_code == 400
    # Zoho's call limit: the run stops reading, says how much is left, and keeps what it read
    from app.audit import fetch

    fetch.MAX_CALLS = 8
    try:
        part = wait(c, admin, f"/api/audit-runs/{c.post(f'/api/clients/{cid}/audit-runs', headers=admin, json=period).json()['id']}")
    finally:
        fetch.MAX_CALLS = 1500
    assert part["status"] == "partial" and part["stats"]["pending"] > 0 and part["stats"]["read"] > 0, part["stats"]

    before = len(zoho.calls)
    r = c.post(f"/api/clients/{cid}/audit-runs", headers=admin, json=period)
    assert r.status_code == 200, r.text
    run = wait(c, admin, f"/api/audit-runs/{r.json()['id']}")
    assert run["status"] == "ready", run["stats"]
    assert not [x for x in zoho.calls[before:] if x[0] != "GET"]  # read only
    by: dict = {}
    for f in run["findings"]:
        by.setdefault(f["check"], {})[f["doc_no"]] = f
    # Rule 37: never paid, paid late and an older unpaid bill; the bill paid in time and the void bill are not there
    r37 = by["rule37"]
    assert set(r37) == {"CH-1", "CH-3", "OLD-1"}
    assert r37["CH-1"]["data"]["itc_reverse"] == 1800 and r37["CH-1"]["data"]["day180"] == "2025-11-28"
    assert r37["CH-3"]["data"]["status"].startswith("Paid late on 2025-12-15")
    # import of services: the AWS bill and the Figma expense, in rupees; the Zoom bill under RCM is fine
    assert set(by["rcm_import"]) == {"AWS-1", "FIGMA-1"}
    assert by["rcm_import"]["AWS-1"]["data"]["taxable"] == 8500 and by["rcm_import"]["AWS-1"]["data"]["igst"] == 1530
    # exports: no LUT on EXP-2, last year's LUT on EXP-4; EXP-3 carries this year's, EXP-5 paid IGST
    assert set(by["lut"]) == {"EXP-2", "EXP-4"}
    assert by["lut"]["EXP-4"]["data"]["problem"] == "LUT on the invoice is not the LUT for FY 2025-26"
    # blocked credit: meals by SAC, the car by HSN, gifts by the account name
    bl = by["blocked"]
    assert set(bl) == {"MEAL-1", "CAR-9", "GIFT-1"}
    assert (bl["CAR-9"]["level"], bl["CAR-9"]["data"]["section"], bl["CAR-9"]["tax"]) == ("blocked", "17(5)(a)", "224000.00")
    assert bl["GIFT-1"]["data"]["matched_by"].startswith("Account") and bl["MEAL-1"]["data"]["matched_by"] == "HSN/SAC 996331"
    # nil / exempt lines, and zero-rated exports listed after them
    cats = [(f["doc_no"], f["data"]["category"]) for f in run["findings"] if f["check"] == "nil_exempt"]
    assert cats[:2] == [("INV-201", "Exempt"), ("INV-201", "No tax and no reason given")]
    assert {d for d, k in cats if k.startswith("Zero rated")} == {"EXP-2", "EXP-3", "EXP-4"}
    # Rule 96A: received after the year, and never received
    r96 = by["r96a"]
    assert set(r96) == {"EXP-1", "EXP-6"}
    assert r96["EXP-1"]["data"]["days_late"] == 49 and r96["EXP-6"]["data"]["status"] == "Not received"
    assert run["stats"]["rule42"]["exempt_turnover"] == 1000  # the line with no reason is listed, not counted
    assert run["stats"]["zoho_url"].startswith("https://books.zoho.in/app/")

    # a reviewer ticks an exception; Excel has a summary and a sheet per check
    fid = r37["CH-1"]["id"]
    assert c.put(f"/api/audit-findings/{fid}", headers=staff, json={"reviewed": True}).status_code == 403
    assert c.put(f"/api/audit-findings/{fid}", headers=admin, json={"reviewed": True, "remark": "Vendor paid in Dec"}).json()["reviewed"]
    x = c.get(f"/api/audit-runs/{run['id']}/excel", headers=admin)
    assert x.status_code == 200 and "GST_audit_" in x.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Summary", "Rule 37 - 180 days", "Import of services - RCM", "Export without LUT", "Blocked & restricted ITC",
                             "Nil rated & exempt", "Rule 96A - export receipts"]
    sh = wb["Rule 37 - 180 days"]
    assert sh.max_row == 5 and sh["A2"].value == "CH-1" and "Vendor paid in Dec" in [c_.value for c_ in sh[2]]

    # a second run reads nothing again (kept copies), carries the review over, and follows the firm's rule switches
    assert c.put("/api/audit/itc-rules", headers=staff, json={"off": ["hsn-motor-car"]}).status_code == 403
    rules = c.put("/api/audit/itc-rules", headers=admin, json={"off": ["hsn-motor-car"], "own": [
        {"match": "account", "pattern": "software", "category": "Software (test rule)", "level": "restricted"}]}).json()
    assert next(x for x in rules if x["code"] == "hsn-motor-car")["is_active"] is False
    before = len(zoho.calls)
    run2 = wait(c, admin, f"/api/audit-runs/{c.post(f'/api/clients/{cid}/audit-runs', headers=admin, json=period).json()['id']}")
    detail_calls = [x for x in zoho.calls[before:] if x[1].count("/") > 3]
    assert not detail_calls and run2["stats"]["read"] == 0 and run2["stats"]["cached"] > 10
    f2 = {(f["check"], f["doc_no"]): f for f in run2["findings"]}
    assert f2[("rule37", "CH-1")]["reviewed"] and f2[("rule37", "CH-1")]["remark"] == "Vendor paid in Dec"
    # with the HSN rule off, the car is still caught by its account name, as restricted
    assert f2[("blocked", "CAR-9")]["level"] == "restricted" and f2[("blocked", "CAR-9")]["data"]["matched_by"].startswith("Account")
    c.put("/api/audit/itc-rules", headers=admin, json={"off": [], "own": []})
    assert c.delete(f"/api/audit-runs/{run2['id']}", headers=admin).status_code == 200
    zoho.books = None


def test_tds_check_from_zoho(c, admin, staff, org, zoho):
    """The ledgers' entries are put back together by transaction; the vendor comes from the bill list, the section from the bill's TDS."""
    o, cid = org["org"], org["client"]
    zoho.extra_accounts = [acc("P1", "Professional Fees", "expense"), acc("T1", "TDS Payable", "other_current_liability"),
                           acc("AP", "Accounts Payable", "accounts_payable"), acc("AR", "Accounts Receivable", "accounts_receivable")]

    def rows(tid, kind, d, no, *ls):
        names = {"P1": "Professional Fees", "T1": "TDS Payable", "AP": "Accounts Payable", "B1": "HDFC Bank", "AR": "Accounts Receivable", "A7": "Sales"}
        return [{"date": d, "account_id": a, "account_name": names[a], "transaction_type": kind, "entity_number": no, "transaction_id": tid,
                 "debit": max(x, 0), "credit": max(-x, 0)} for a, x in ls]

    zoho.ledger_rows = [*rows("TB1", "bill", "2025-05-10", "PF-1", ("P1", 40000), ("AP", -40000)),
                        *rows("TB2", "bill", "2025-06-10", "PF-2", ("P1", 60000), ("AP", -58800), ("T1", -1200)),
                        *rows("TE1", "expense", "2025-06-12", "", ("P1", 7000), ("B1", -7000)),
                        *rows("TI1", "invoice", "2025-06-13", "S-1", ("AR", 90000), ("A7", -90000))]
    old = zoho.books
    zoho.books = {"bill": {"TB1": _bk("bill", "TB1", "PF-1", "2025-05-10", 40000, 0, [], "V1", vendor_name="Cloud Hosting Co"),
                           "TB2": {**_bk("bill", "TB2", "PF-2", "2025-06-10", 60000, 0, [], "V1", vendor_name="Cloud Hosting Co"), "tds_tax_id": "TDSC"}}, "expense": {}, "vendorcredit": {}}
    try:
        r = c.post(f"/api/orgs/{o}/zoho/sync", headers=admin)
        assert r.status_code == 200, r.text
        from app.core.db import session_factory, set_tenant
        from app.models import Org, TdsTax
        with session_factory()() as db:
            set_tenant(db, None, True)
            db.add(TdsTax(firm_id=db.get(Org, o).firm_id, org_id=o, external_id="TDSC", name="Payment of contractors for Others", rate=2,
                          section="contract_payments_other_individual_or_huf"))
            db.commit()
        body = {"org_id": o, "area": "income_tax", "period_from": "2025-04-01", "period_to": "2026-03-31"}
        assert c.post(f"/api/clients/{cid}/audit-runs", headers=admin, json={**body, "period_from": "2025-05-01"}).status_code == 400
        c.put(f"/api/orgs/{o}/tds-setup", headers=admin, json={"fy": "2025-26", "payer": {"kind": "company"}})
        r = c.post(f"/api/clients/{cid}/audit-runs", headers=admin, json=body)
        assert r.status_code == 200, r.text
        run = wait(c, admin, f"/api/audit-runs/{r.json()['id']}")
        assert run["status"] == "ready", run["stats"]
        got = {f["check"]: f for f in run["findings"] if f["zoho_id"] in ("TB1", "TB2", "TE1")}
        assert set(got) == {"not_deducted", "section", "direct"}, run["findings"]
        assert got["not_deducted"]["party"] == "Cloud Hosting Co" and got["not_deducted"]["data"]["due"] == 4000
        assert got["section"]["data"]["used"] == "194C" and got["section"]["data"]["shortfall"] == 4800
        # a second run opens no bill again
        before = sum(1 for m in zoho.calls if m[1].endswith("/bills/TB2"))
        run = wait(c, admin, f"/api/audit-runs/{c.post(f'/api/clients/{cid}/audit-runs', headers=admin, json=body).json()['id']}")
        assert run["status"] == "ready" and sum(1 for m in zoho.calls if m[1].endswith("/bills/TB2")) == before
    finally:
        zoho.books, zoho.ledger_rows, zoho.extra_accounts = old, None, []


def _pdf(lines: list[str]) -> bytes:
    import io

    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    cv = canvas.Canvas(buf, pagesize=A4)
    y = 800
    for ln in lines:
        cv.drawString(30, y, ln)
        y -= 16
    cv.save()
    return buf.getvalue()


def returns_folder() -> list[tuple[str, bytes]]:
    itm = lambda tx, **kw: {"num": 1, "itm_det": {"txval": tx, **kw}}  # noqa: E731
    r1_sep = {"gstin": BUYER, "fp": "092025",
              "b2b": [{"ctin": "27AABCA4321K1ZW", "inv": [{"inum": "INV-201", "idt": "01-09-2025", "val": 13800, "pos": "27", "rchrg": "N",
                                                         "inv_typ": "R", "itms": [itm(10000, rt=18, iamt=1800)]},
                                                        {"inum": "INV-999", "idt": "20-09-2025", "val": 1180, "pos": "27", "rchrg": "N",
                                                         "inv_typ": "R", "itms": [itm(1000, rt=18, iamt=180)]}]}],
              "nil": {"inv": [{"sply_ty": "INTRB2B", "nil_amt": 1000, "expt_amt": 1000, "ngsup_amt": 0}]}}
    b3_sep = {"gstin": BUYER, "ret_period": "092025",
              "sup_details": {"osup_det": {"txval": 11000, "iamt": 1980, "camt": 0, "samt": 0, "csamt": 0},
                              "osup_zero": {"txval": 0, "iamt": 0, "csamt": 0}, "osup_nil_exmp": {"txval": 2000},
                              "isup_rev": {"txval": 0, "iamt": 0, "camt": 0, "samt": 0, "csamt": 0}, "osup_nongst": {"txval": 0}},
              "itc_elg": {"itc_avl": [{"ty": "IMPG", "iamt": 0, "csamt": 0}, {"ty": "IMPS", "iamt": 0, "csamt": 0},
                                      {"ty": "ISRC", "iamt": 0, "camt": 0, "samt": 0, "csamt": 0}, {"ty": "ISD", "iamt": 0, "camt": 0, "samt": 0, "csamt": 0},
                                      {"ty": "OTH", "iamt": 0, "camt": 90, "samt": 90, "csamt": 0}],
                          "itc_rev": [{"ty": "RUL", "iamt": 0, "camt": 0, "samt": 0, "csamt": 0}, {"ty": "OTH", "iamt": 0, "camt": 0, "samt": 0, "csamt": 0}],
                          "itc_net": {"iamt": 0, "camt": 90, "samt": 90, "csamt": 0}}}
    b3_oct = _pdf(["Form GSTR-3B", f"GSTIN {BUYER}", "Year 2025-26", "Period October",
                   "3.1 Details of Outward supplies and inward supplies liable to reverse charge",
                   "(a) Outward taxable supplies (other than zero rated, nil rated and exempted) 1,000.00 180.00 0.00 0.00 0.00",
                   "(b) Outward taxable supplies (zero rated) 0.00 0.00 0.00 0.00 0.00",
                   "(c) Other outward supplies (nil rated, exempted) 0.00 0.00 0.00 0.00 0.00",
                   "(d) Inward supplies (liable to reverse charge) 0.00 0.00 0.00 0.00 0.00",
                   "(e) Non-GST outward supplies 0.00 0.00 0.00 0.00 0.00",
                   "4. Eligible ITC", "A. ITC Available (whether in full or part)", "(1) Import of goods 0.00 0.00 0.00 0.00",
                   "(2) Import of services 0.00 0.00 0.00 0.00", "(3) Inward supplies liable to reverse charge (other than 1 & 2 above)",
                   "0.00 0.00 0.00 0.00", "(4) Inward supplies from ISD 0.00 0.00 0.00 0.00", "(5) All other ITC 500.00 1,12,000.00 1,12,000.00 0.00",
                   "B. ITC Reversed", "(1) As per rules 38,42 & 43 of CGST Rules and section 17(5) 0.00 1,12,000.00 1,12,000.00 0.00",
                   "(2) Others 0.00 0.00 0.00 0.00", "C. Net ITC available (A-B) 500.00 0.00 0.00 0.00",
                   "5 Values of exempt, nil-rated and non-GST inward supplies"])
    r1_oct = _pdf(["GSTR-1", f"GSTIN {BUYER}", "Tax Period: October 2025", "4A, 4B, 6B, 6C - B2B, SEZ, DE Invoices",
                   "Total 1 1,180.00 1,000.00 180.00 0.00 0.00 0.00", "7 - B2C (Others)", "Total 0.00 0.00 0.00 0.00 0.00"])
    r1a_oct = _pdf(["FILED FORM GSTR-1A", "Amendment of outward supplies of goods or services for current tax period",
                    "Financial year 2025-26", "Tax period October", f"1 GSTIN {BUYER}",
                    "7- Taxable supplies (Net of debit and credit notes) to unregistered persons - B2CS (Others)",
                    "IP Address: 1.2.3.4", "FILED", "Description No. of records Document Type Value (₹) Integrated Tax (₹)",
                    "Total 1 Net Value 200.00 36.00 0.00 0.00 0.00"])
    b2b = lambda prd, rows: {"data": {"gstin": BUYER, "rtnprd": prd, "docdata": {"b2b": [  # noqa: E731
        {"ctin": "27AAJCA1234B1Z9", "trdnm": "Cloud Hosting Co", "inv": rows}], "cdnr": [
        {"ctin": "27AAJCA1234B1Z9", "trdnm": "Cloud Hosting Co", "nt": [{"ntnum": "VC-1", "typ": "C", "dt": "05-10-2025", "val": 118,
                                                                       "items": [{"txval": 100, "igst": 18, "cgst": 0, "sgst": 0, "cess": 0}]}]}]
        if prd == "102025" else []}}}
    b2b_oct = b2b("102025", [{"inum": "CAR-9", "dt": "01-10-2025", "val": 1024000, "rev": "N", "itcavl": "Y",
                              "items": [{"txval": 800000, "igst": 0, "cgst": 112000, "sgst": 112000, "cess": 0}]},
                             {"inum": "OLD-7", "dt": "15-03-2025", "val": 3277.8, "rev": "N", "itcavl": "Y",
                              "items": [{"txval": 2777.8, "igst": 500, "cgst": 0, "sgst": 0, "cess": 0}]}])
    b2b_apr = b2b("042026", [{"inum": "LATE-1", "dt": "20-03-2026", "val": 1100, "rev": "N", "itcavl": "Y",
                              "items": [{"txval": 1000, "igst": 0, "cgst": 50, "sgst": 50, "cess": 0}]}])
    two_a_sep = {"gstin": BUYER, "fp": "092025", "b2b": [{"ctin": "27AAJCA1234B1Z9", "cfs": "Y", "inv": [
        {"inum": "MEAL-1", "idt": "10-09-2025", "val": 1180, "pos": "29", "rchrg": "N", "itms": [itm(1000, rt=18, camt=90, samt=90)]}]}]}
    return [("GSTR1_092025.json", json.dumps(r1_sep).encode()), ("GSTR3B_092025.json", json.dumps(b3_sep).encode()),
            ("GSTR3B October.pdf", b3_oct), ("GSTR1 Oct 2025.pdf", r1_oct), ("GSTR1A Oct 2025.pdf", r1a_oct), ("GSTR2B_102025.json", json.dumps(b2b_oct).encode()),
            ("GSTR2B_042026.json", json.dumps(b2b_apr).encode()), ("GSTR2A_092025.json", json.dumps(two_a_sep).encode()),
            ("notes.txt", b"hello")]


def test_gst_returns_vs_books(c, admin, staff, org, zoho):
    import io
    import zipfile

    from openpyxl import load_workbook

    o, cid = org["org"], org["client"]
    zoho.books = audit_books()
    # the ITC ledgers: Oct's car bill posted 1,12,000 to each, and a journal reversed it as blocked credit; Sep's meal bill
    zoho.itc_ledgers = {
        ("L-C", "Input CGST"): [{"transaction_date": "2025-09-10", "transaction_type": "bill", "debit_amount": 90},
                                {"transaction_date": "2025-10-01", "transaction_type": "bill", "debit_amount": 112000},
                                {"transaction_date": "2025-10-31", "transaction_type": "journal", "entry_number": "JV-7",
                                 "credit_amount": 112000, "description": "Motor car: blocked under 17(5)"},
                                {"transaction_date": "2024-12-01", "transaction_type": "journal", "credit_amount": 5},  # outside the year
                                # the month's set-off: ITC used to pay output tax, no reversal
                                {"transaction_date": "2025-10-31", "transaction_type": "journal", "entry_number": "SO-10",
                                 "transaction_id": "T-SO", "credit_amount": 100000, "description": "Set-off Entry - Oct'25"}],
        ("L-O", "Output CGST"): [{"transaction_date": "2025-10-31", "transaction_type": "journal", "entry_number": "SO-10",
                                  "transaction_id": "T-SO", "debit_amount": 100000}],
        ("L-S", "Input SGST"): [{"transaction_date": "2025-09-10", "transaction_type": "bill", "debit_amount": 90},
                                {"transaction_date": "2025-10-01", "transaction_type": "bill", "debit_amount": 112000},
                                {"transaction_date": "2025-10-31", "transaction_type": "journal", "entry_number": "JV-7",
                                 "credit_amount": 112000}],
        ("L-X", "Reverse Charge Tax Input but not due"): [{"transaction_date": "2025-10-01", "transaction_type": "bill", "debit_amount": 1}]}
    zoho.books["creditnote"] = {"CN1": _bk("invoice", "CN1", "CN-1", "2025-09-15", 1180, 0, [_li(1000, 18, "8471")], party="C1",
                                           tax_total=180, place_of_supply="MH") | {"creditnote_id": "CN1", "creditnote_number": "CN-1"}}
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as z:
        for name, data in returns_folder():
            z.writestr(f"returns/{name}", data)
    assert c.post(f"/api/clients/{cid}/gst-returns", headers=staff, data={"org_id": o},
                  files=[("files", ("r.zip", zip_buf.getvalue()))]).status_code == 403
    r = c.post(f"/api/clients/{cid}/gst-returns", headers=admin, data={"org_id": o}, files=[("files", ("returns.zip", zip_buf.getvalue()))])
    assert r.status_code == 200, r.text
    got = {(f["kind"], f["period"], f["source"]) for f in r.json()["added"]}
    assert got == {("GSTR1", "2025-09", "json"), ("GSTR3B", "2025-09", "json"), ("GSTR3B", "2025-10", "pdf"), ("GSTR1", "2025-10", "pdf"),
                   ("GSTR1A", "2025-10", "pdf"), ("GSTR2B", "2025-10", "json"), ("GSTR2B", "2026-04", "json"), ("GSTR2A", "2025-09", "json")}, got
    assert not any(f["warnings"] for f in r.json()["added"]), r.json()["added"]
    assert len(c.get(f"/api/orgs/{o}/gst-returns", headers=admin).json()) == 8
    rr = c.post(f"/api/orgs/{o}/gst-returns/reread", headers=admin)
    assert rr.status_code == 200 and rr.json() == {"changed": [], "failed": [], "details": [], "quiet": 0}, rr.text

    assert c.post(f"/api/clients/{cid}/gst-recos", headers=admin, json={"org_id": o, "fy": "2025-2026"}).status_code == 400
    none = c.post(f"/api/clients/{cid}/gst-recos", headers=admin, json={"org_id": o, "fy": "2024-25"})
    assert none.status_code == 400 and "FY 2025-26" in none.json()["detail"]
    rec = c.post(f"/api/clients/{cid}/gst-recos", headers=admin, json={"org_id": o, "fy": "2025-26"})
    assert rec.status_code == 200, rec.text
    res = wait(c, admin, f"/api/gst-recos/{rec.json()['id']}")
    assert res["status"] == "ready", res["stats"]
    t = {x["code"]: x for x in res["result"]["tables"]}
    sep = lambda code: next(r for r in t[code]["rows"] if r["period"] == "2025-09")  # noqa: E731
    octo = lambda code: next(r for r in t[code]["rows"] if r["period"] == "2025-10")  # noqa: E731
    # GSTR-1 Sep: 11,000 taxable against books 10,000 less the 1,000 credit note; IGST from the place of supply
    assert sep("r1_books")["cells"][0] == [11000, 9000, 2000]
    assert sep("r1_books")["cells"][1] == [1980, 1620, 360]
    assert sep("r1_3b")["cells"][0] == [11000, 11000, 0]
    assert octo("r1_books")["cells"][0][0] == 1200  # from the GSTR-1 PDF plus the GSTR-1A's B2CS
    assert res["result"]["coverage"]["2025-10"]["GSTR1A"] == "pdf"
    assert next(r for r in t["r1_books"]["rows"] if r["period"] == "2025-11")["note"] == "GSTR-1 not uploaded"
    # nil / exempt
    secs = [m["key"] for m in t["r1_sections"]["measures"]]
    assert sep("r1_sections")["cells"][secs.index("nil")] == [2000, 2000, 0]
    # ITC: Sep 3B 90/90 against the meal bill; Oct from the 3B PDF against the car bill
    # ITC, net: 3B 4C against what the ITC ledgers moved by. Sep: 90 on the meal bill each side
    assert sep("itc_books")["cells"][1] == [90, 90, 0]
    # Oct: 3B 4A 2,24,500 less 4B(1) 2,24,000 on the car; ledger: the car bill 1,12,000 less the JV-7 reversal
    assert octo("itc_books")["cells"][1] == [0, 0, 0] and octo("itc_books")["cells"][0][0] == 500
    parts = [m["key"] for m in t["itc_net_parts"]["measures"]]
    oc = dict(zip(parts, [c[0] for c in octo("itc_net_parts")["cells"]]))
    assert (oc["b3_4a"], oc["b3_4b"], oc["b3_4c"]) == (224500, 224000, 500)
    assert (oc["bk_docs"], oc["bk_other"], oc["bk_net"], oc["bk_app"]) == (224000, -224000, 0, 224000)
    jv = next(d for d in res["result"]["details"] if d["code"] == "itc_ledger")["rows"]
    assert [(r["number"], r["ledger"], r["amount"]) for r in jv] == [("JV-7", "Input CGST", -112000), ("JV-7", "Input SGST", -112000)]
    so = next(d for d in res["result"]["details"] if d["code"] == "itc_setoff")["rows"]
    assert [(r["number"], r["ledger"], r["amount"]) for r in so] == [("SO-10", "Input CGST", -100000)]
    assert oc["bk_setoff"] == -100000
    assert octo("itc_3b_only")["cells"][1] == [224000]  # 4B(1)
    # 3B vs 2A/2B: Sep from 2A, Oct from 2B (less its credit note)
    assert sep("itc_2a")["cells"][1] == [90, 90, 0] and "from GSTR-2A" in sep("itc_2a")["note"]
    assert octo("itc_2a")["cells"][0] == [500, 482, 18]
    # detail: the invoice only in GSTR-1
    inv = {r["no"]: r for r in res["result"]["details"][0]["rows"]}
    assert inv["INV-999"]["status"] == "Only in GSTR-1" and "INV-201" not in inv
    sup = {r["gstin"]: r for r in res["result"]["details"][1]["rows"]}
    assert sup["27AAJCA1234B1Z9"]["status"] in ("Differs", "Matches")
    # the annual ITC statement
    rows = {r["key"]: r for r in res["result"]["annual_rows"]}
    assert rows["1"]["value"] == {"cgst": 112050, "sgst": 112050, "igst": 0}
    assert rows["2"]["value"]["igst"] == 500 and rows["6"]["value"]["cgst"] == 50 and rows["7"]["value"]["igst"] == 18
    assert rows["8"]["value"]["cgst"] == 112540  # meal 90 + car 1,12,000 + gifts 450
    assert rows["9"]["value"]["cgst"] == 2250  # CH-1, CH-3 and OLD-1 (dated Dec-2024, its 180 days ran out in May-2025)
    assert rows["12"]["value"] == {"cgst": 90, "sgst": 90, "igst": 500}
    a = rows["A"]["value"]["cgst"]
    assert a == 112050 and rows["C"]["value"]["cgst"] == r2_(90 - rows["B"]["value"]["cgst"])
    # a line changed by hand needs a reason, and keeps the worked-out figure
    rid = res["id"]
    assert c.put(f"/api/gst-recos/{rid}/annual", headers=admin, json={"lines": {"5": {"cgst": 10, "sgst": 10, "igst": 0}}}).status_code == 400
    assert c.put(f"/api/gst-recos/{rid}/annual", headers=admin, json={"lines": {"A": {"cgst": 1, "note": "x"}}}).status_code == 400
    up = c.put(f"/api/gst-recos/{rid}/annual", headers=admin, json={"lines": {"5": {"cgst": 10, "sgst": 10, "igst": 0, "note": "ISD invoice"}}}).json()
    r5 = next(r for r in up["result"]["annual_rows"] if r["key"] == "5")
    assert r5["changed"] and r5["value"]["cgst"] == 10 and r5["computed"]["cgst"] == 0
    assert next(r for r in up["result"]["annual_rows"] if r["key"] == "A")["value"]["cgst"] == 112060
    x = c.get(f"/api/gst-recos/{rid}/excel", headers=admin)
    assert x.status_code == 200
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames[:3] == ["Summary", "Annual ITC reconciliation", "GSTR-1 vs Books"]
    sh = wb["Annual ITC reconciliation"]
    assert sh["A1"].value == "GST – ITC Reconciliation for FY 2025-26"
    assert [sh.cell(4, i).value for i in range(1, 6)] == ["Sl. No.", "Particulars", "CGST (₹)", "SGST (₹)", "IGST (₹)"]
    assert "GSTR-1 invoice differences" in wb.sheetnames and "Supplier-wise 2A-2B vs books" in wb.sheetnames
    # a re-run keeps the hand-changed line
    rec2 = wait(c, admin, f"/api/gst-recos/{c.post(f'/api/clients/{cid}/gst-recos', headers=admin, json={'org_id': o, 'fy': '2025-26'}).json()['id']}")
    assert next(r for r in rec2["result"]["annual_rows"] if r["key"] == "5")["changed"]
    # ITC ledgers: by name until mapped; a mapping decides alone (here SGST's ledger put under IGST, to see it move)
    il = c.get(f"/api/orgs/{o}/itc-ledgers", headers=admin).json()
    by = {x["name"]: x for x in il["ledgers"]}
    assert not il["mapped"] and by["Input CGST"]["head"] == "cgst" and by["Reverse Charge Tax Input but not due"]["head"] is None
    assert not by["Reverse Charge Tax Input but not due"]["looks_itc"]
    assert c.put(f"/api/orgs/{o}/itc-ledgers", headers=staff, json={"cgst": ["Input CGST"]}).status_code == 403
    assert c.put(f"/api/orgs/{o}/itc-ledgers", headers=admin, json={"cgst": ["Input CGST"], "igst": ["Input CGST"]}).status_code == 400
    put = c.put(f"/api/orgs/{o}/itc-ledgers", headers=admin, json={"cgst": ["Input CGST"], "igst": ["Input SGST"]}).json()
    assert put["mapped"] and {x["name"]: x["head"] for x in put["ledgers"]}["Input SGST"] == "igst"
    rec3 = wait(c, admin, f"/api/gst-recos/{c.post(f'/api/clients/{cid}/gst-recos', headers=admin, json={'org_id': o, 'fy': '2025-26'}).json()['id']}")
    sep3 = next(r for r in next(x for x in rec3["result"]["tables"] if x["code"] == "itc_books")["rows"] if r["period"] == "2025-09")
    assert (sep3["cells"][0][1], sep3["cells"][1][1], sep3["cells"][2][1]) == (90, 90, 0)  # IGST, CGST, SGST books
    assert rec3["result"]["itc_ledgers"]["used"] == ["Input CGST", "Input SGST"] and rec3["result"]["itc_ledgers"]["mapped"]
    c.put(f"/api/orgs/{o}/itc-ledgers", headers=admin, json={})  # back to the name match
    # a ledger read that fails never fails the run: the books side is the ITC on documents, with a note
    zoho.report_down = True
    rec4 = wait(c, admin, f"/api/gst-recos/{c.post(f'/api/clients/{cid}/gst-recos', headers=admin, json={'org_id': o, 'fy': '2025-26'}).json()['id']}")
    zoho.report_down = False
    assert rec4["status"] == "ready", rec4["stats"]
    assert any("ITC ledgers couldn't be read" in w for w in rec4["result"]["warnings"])
    oct4 = next(r for r in next(x for x in rec4["result"]["tables"] if x["code"] == "itc_books")["rows"] if r["period"] == "2025-10")
    assert oct4["cells"][1][1] == 112000  # CGST on the car bill, as the documents carry it
    assert not c.get(f"/api/orgs/{o}/itc-ledgers", headers=admin).json()["mapped"]
    # check first, then keep what the user ticked
    folder = {n.split("/")[-1]: zipfile.ZipFile(zip_buf).read(n) for n in zipfile.ZipFile(zip_buf).namelist()}
    nov_named_dec = _pdf(["FORM GSTR-1", f"GSTIN {BUYER}", "Tax period November", "Financial year 2025-26", "Tax Period: November 2025",
                          "7- Taxable supplies to unregistered persons - B2CS (Others)", "Total 1 Net Value 100.00 18.00 0.00 0.00 0.00"])
    other_oct = _pdf(["FORM GSTR-1", f"GSTIN {BUYER}", "Tax Period: October 2025",
                      "7- Taxable supplies to unregistered persons - B2CS (Others)", "Total 1 Net Value 50.00 9.00 0.00 0.00 0.00"])
    files = [("files", ("GSTR1A Oct 2025.pdf", folder["GSTR1A Oct 2025.pdf"])), ("files", ("GSTR1 Dec 2025.pdf", nov_named_dec)),
             ("files", ("GSTR1 Oct again.pdf", other_oct)), ("files", ("copy.pdf", other_oct))]
    before = len(c.get(f"/api/orgs/{o}/gst-returns", headers=admin).json())
    chk = c.post(f"/api/clients/{cid}/gst-returns/check", headers=admin, data={"org_id": o}, files=files)
    assert chk.status_code == 200, chk.text
    it = {x["filename"]: x for x in chk.json()["items"]}
    assert len(c.get(f"/api/orgs/{o}/gst-returns", headers=admin).json()) == before  # nothing kept yet
    assert not it["GSTR1A Oct 2025.pdf"]["take"] and "Already on file" in it["GSTR1A Oct 2025.pdf"]["issues"][0]["text"]
    dec = it["GSTR1 Dec 2025.pdf"]
    assert dec["take"] and dec["period"] == "2025-11" and any("file name says Dec-25" in x["text"] for x in dec["issues"])
    assert any(x["text"].startswith("Replaces GSTR1 Oct 2025.pdf") for x in it["GSTR1 Oct again.pdf"]["issues"])
    assert not it["copy.pdf"]["take"] and "same file as GSTR1 Oct again.pdf" in it["copy.pdf"]["issues"][0]["text"]
    keep = [x["upload_id"] for x in chk.json()["items"] if x["take"]]
    cf = c.post(f"/api/clients/{cid}/gst-returns/confirm", headers=admin, json={"org_id": o, "upload_ids": keep})
    assert cf.status_code == 200 and {f["filename"] for f in cf.json()["added"]} == {"GSTR1 Dec 2025.pdf", "GSTR1 Oct again.pdf"}
    assert c.post(f"/api/clients/{cid}/gst-returns/confirm", headers=admin, json={"org_id": o, "upload_ids": keep}).json()["added"] == []
    assert len(c.get(f"/api/orgs/{o}/gst-returns", headers=admin).json()) == before + 2
    dry = c.post(f"/api/orgs/{o}/gst-returns/reread?apply=false", headers=admin).json()
    assert dry["changed"] == []
    zoho.books = None


def r2_(v):
    return round(v + 0.0, 2)


def test_second_zoho_account(c, admin, staff, org, zoho):
    """A second Zoho account on another data center is added beside the first; each link uses the account that sees it."""
    o = org["org"]
    ov = c.get("/api/admin/zoho", headers=admin).json()
    (india,) = ov["logins"]
    url = c.post("/api/admin/zoho/connect", headers=admin, json={"data_center": "com", "label": "mshco (US)"}).json()["url"]
    u = urlparse(url)
    state = parse_qs(u.query)["state"][0]
    assert u.netloc == "accounts.zoho.in"  # the API client's own data center; Zoho sends the user on to theirs
    r = c.get("/api/zoho/callback", params={"code": "us-code", "state": state, "accounts-server": "https://accounts.zoho.com"},
              follow_redirects=False)
    assert "zoho=connected" in r.headers["location"] and "n=1" in r.headers["location"], r.headers["location"]
    ov = c.get("/api/admin/zoho", headers=admin).json()
    assert [lg["label"] for lg in ov["logins"]] == [india["label"], "mshco (US)"] and all(lg["status"] == "connected" for lg in ov["logins"])
    us = ov["logins"][1]
    assert us["data_center"] == "com" and "refresh_token" not in json.dumps(ov)
    zs = {z["organization_id"]: z for z in ov["organizations"]}
    assert zs["800001"]["login_id"] == us["id"] and zs[ZORG]["login_id"] == india["id"]
    # link the US organization to a company in the app; the India links keep working
    other = next(x for x in ov["app_orgs"] if x["zoho_org_id"] is None)
    assert c.post("/api/admin/zoho/links", headers=admin, json={"zoho_org_id": "800001", "org_id": other["org_id"]}).status_code == 200
    st = c.get(f"/api/orgs/{other['org_id']}/zoho", headers=admin).json()
    assert st["status"] == "connected" and st["login_label"] == "mshco (US)"
    assert c.post(f"/api/orgs/{other['org_id']}/zoho/sync", headers=admin).status_code == 200
    assert c.get(f"/api/orgs/{o}/zoho", headers=admin).json()["status"] == "connected"
    # "add another" that Zoho answers with the US account already here: no third, its name kept, and the user is told
    url = c.post("/api/admin/zoho/connect", headers=admin, json={"data_center": "in", "label": "someone else"}).json()["url"]
    r = c.get("/api/zoho/callback", params={"code": "us-code", "state": parse_qs(urlparse(url).query)["state"][0],
                                            "accounts-server": "https://accounts.zoho.com"}, follow_redirects=False)
    assert "zoho=same" in r.headers["location"] and "mshco" in r.headers["location"]
    ov = c.get("/api/admin/zoho", headers=admin).json()
    assert [lg["label"] for lg in ov["logins"]] == [india["label"], "mshco (US)"]
    # "sign in again" to the India account that Zoho answers with the US account: refused, the India sign-in kept
    url = c.post("/api/admin/zoho/connect", headers=admin, json={"login_id": india["id"]}).json()["url"]
    r = c.get("/api/zoho/callback", params={"code": "us-code", "state": parse_qs(urlparse(url).query)["state"][0],
                                            "accounts-server": "https://accounts.zoho.com"}, follow_redirects=False)
    assert "zoho=error" in r.headers["location"] and "Nothing+was+changed" in r.headers["location"], r.headers["location"]
    assert c.get(f"/api/orgs/{o}/zoho", headers=admin).json()["status"] == "connected"
    assert c.get("/api/admin/zoho", headers=admin).json()["logins"][0]["data_center"] == india["data_center"]
    # signing out of one leaves the other
    ov = c.delete(f"/api/admin/zoho/logins/{us['id']}", headers=admin).json()
    assert [lg["id"] for lg in ov["logins"]] == [india["id"]]
    assert c.get(f"/api/orgs/{other['org_id']}/zoho", headers=admin).json()["status"] == "signin_needed"
    assert c.get(f"/api/orgs/{o}/zoho", headers=admin).json()["status"] == "connected"
    # adding it back restores its link
    url = c.post("/api/admin/zoho/connect", headers=admin, json={"data_center": "com", "label": "mshco (US)"}).json()["url"]
    c.get("/api/zoho/callback", params={"code": "us-code", "state": parse_qs(urlparse(url).query)["state"][0],
                                        "accounts-server": "https://accounts.zoho.com"}, follow_redirects=False)
    assert c.get(f"/api/orgs/{other['org_id']}/zoho", headers=admin).json()["status"] == "connected"
    assert c.put(f"/api/admin/zoho/logins/{india['id']}", headers=staff, json={"label": "x"}).status_code == 403
    ov = c.put(f"/api/admin/zoho/logins/{india['id']}", headers=admin, json={"label": "sreshtaglobal (India)"}).json()
    assert ov["logins"][0]["label"] == "sreshtaglobal (India)"
    c.delete(f"/api/admin/zoho/links/{other['org_id']}", headers=admin)


def test_banking_every_account_history_salary_tds(c, admin, staff, org, zoho):
    """Banking › From Zoho › every bank account: suggestions from what Zoho booked before, salaries, own transfers, TDS short receipts."""
    o, cid = org["org"], org["client"]
    zoho.extra_banks = [{"account_id": "B2", "account_name": "ICICI Current", "account_type": "bank"}]
    zoho.extra_accounts = [acc("A8", "Salaries and Employee Wages", "expense")]
    zoho.more_invoices = [{"invoice_id": "I2", "invoice_number": "INV-102", "customer_name": "Beta Retail LLP", "customer_id": "C2",
                           "date": "2026-11-01", "total": 23600, "balance": 23600}]
    w = {"debit_or_credit": "credit", "transaction_type": "withdrawal"}
    d = {"debit_or_credit": "debit", "transaction_type": "deposit"}
    zoho.uncat = {
        "B1": [{"transaction_id": "T9", "date": "2026-11-20", "amount": 50000, **w, "description": "IB FUNDS TRANSFER TO ICICI CURRENT"}],
        "B2": [
            {"transaction_id": "U1", "date": "2026-11-21", "amount": 50000, **d, "description": "NEFT CR-HDFC0000001-TEST CO-N556677889"},
            {"transaction_id": "U2", "date": "2026-11-30", "amount": 25000, **w, "description": "UPI-RAMESH KUMAR-ramesh@okaxis-UTIB0001-433311112222-SALARY"},
            {"transaction_id": "U3", "date": "2026-11-15", "amount": 5000, **w, "description": "UPI-RAMESH KUMAR-ramesh@okaxis-UTIB0001-433300001111-ADV"},
            {"transaction_id": "U4", "date": "2026-11-30", "amount": 18000, **w, "description": "UPI-SURESH M-suresh.m@okhdfc-HDFC0001-433322223333-NOV"},
            {"transaction_id": "U5", "date": "2026-11-05", "amount": 45000, **w, "description": "NEFT DR-SBIN0001234-SHREE RENTALS-N998877665 NOV RENT"},
            {"transaction_id": "U6", "date": "2026-11-25", "amount": 23200, **d, "description": "NEFT CR-ICIC0000555-BETA RETAIL LLP-N1122334455"},
        ]}
    sal = lambda i, dt, amt, vpa, who: {"transaction_id": i, "date": dt, "amount": amt, **w, "status": "categorized", "transaction_type": "expense",
                                        "description": f"UPI-{who}-{vpa}-UTIB0001-4333{i}-SALARY", "offset_account_name": "Salaries and Employee Wages"}
    zoho.booked = {"B2": [
        sal("H1", "2026-10-31", 25000, "ramesh@okaxis", "RAMESH KUMAR"), sal("H2", "2026-09-30", 25000, "ramesh@okaxis", "RAMESH KUMAR"),
        sal("H3", "2026-08-31", 24500, "ramesh@okaxis", "RAMESH KUMAR"),
        sal("H4", "2026-10-31", 18000, "suresh.m@okhdfc", "SURESH M"), sal("H5", "2026-09-30", 18000, "suresh.m@okhdfc", "SURESH M"),
        {"transaction_id": "H6", "date": "2026-10-05", "amount": 45000, **w, "status": "categorized", "transaction_type": "expense",
         "description": "NEFT DR-SBIN0001234-SHREE RENTALS-N12121212 OCT RENT", "offset_account_name": None},
        {"transaction_id": "H7", "date": "2026-09-05", "amount": 45000, **w, "status": "categorized", "transaction_type": "expense",
         "description": "NEFT DR-SBIN0001234-SHREE RENTALS-N34343434 SEP RENT", "offset_account_name": "Rent Expense"},
        {"transaction_id": "H8", "date": "2026-11-02", "amount": 999, **w, "status": "uncategorized", "description": "NOT BOOKED YET"},
    ]}
    # H6 came from an expense: its account is on the expense (joined on the id)
    zoho.expenses = [{"expense_id": "H6", "date": "2026-10-05", "total": 45000, "account_name": "Rent Expense", "paid_through_account_id": "B2",
                      "vendor_name": "Shree Rentals", "description": "NEFT DR-SBIN0001234-SHREE RENTALS-N12121212 OCT RENT"},
                     {"expense_id": "X1", "date": "2026-10-09", "total": 100, "account_name": "Staff Welfare", "paid_through_account_id": "ZZ"}]
    try:
        r = c.post(f"/api/orgs/{o}/zoho/sync", headers=admin)
        assert r.status_code == 200, r.text
        # an earlier session this week read (an empty) history: read it again on request
        job = wait_job(c, admin, c.post(f"/api/orgs/{o}/banking-history/read", headers=staff).json()["job_id"])
        assert job["status"] == "done", job
        assert job["result"]["added"] == 8 and not job["result"]["partial"]  # 7 booked bank lines (not the uncategorized one) + 1 expense from a bank
        r = c.post(f"/api/clients/{cid}/bank-sessions/zoho", headers=staff, json={"org_id": o})
        assert r.status_code == 200, r.text
        assert r.json()["bank_account"] == "All bank accounts" and r.json()["bank_account_id"] is None
        s = wait(c, admin, f"/api/bank-sessions/{r.json()['id']}")
        assert s["status"] == "ready", s
        sid = s["id"]
        assert s["stats"]["load"]["accounts"] == {"HDFC Bank": 4, "ICICI Current": 6}
        assert "history" not in s["stats"]  # read minutes ago: not again
        rv = c.get(f"/api/bank-sessions/{sid}/review", headers=admin).json()
        ledgers = {a["name"]: a["id"] for a in rv["accounts"]}
        banks = {v: int(k) for k, v in rv["banks"].items()}
        assert rv["salary_account_ids"] == [ledgers["Salaries and Employee Wages"]]  # by its name, until chosen in settings
        by = {l["zoho_id"]: l for l in rv["lines"]}
        assert by["U2"]["bank_account_id"] == banks["ICICI Current"] and by["T9"]["bank_account_id"] == banks["HDFC Bank"]

        # TDS: 23,600 less 2% on 20,000 before GST
        (tds,) = [m for m in rv["matches"] if m["pass"] == "tds"]
        assert tds["items"][0]["number"] == "INV-102" and tds["difference"] == "400.00" and "2% TDS" in tds["reason"]
        assert tds["lines"][0]["zoho_id"] == "U6"

        # salary: Suresh as always -> high; Ramesh paid twice in November -> flagged, never bulk-approved
        su = by["U4"]["suggestion"]
        assert su["salary"] and su["source"] == "zoho" and su["score"] == 90 and not su["flags"]
        assert by["U4"]["account_id"] == ledgers["Salaries and Employee Wages"]
        ra_adv, ra = by["U3"]["suggestion"], by["U2"]["suggestion"]
        assert ra_adv["salary"] and ra_adv["score"] <= 80 and "differs from the usual" in ra_adv["flags"][0]
        assert ra["salary"] and ra["score"] <= 80 and any("Second salary payment" in f for f in ra["flags"])
        assert "3 of 3 times" in ra["reason"] and "₹25,000" in ra["reason"]
        # rent: booked to Rent Expense twice before (once known only from the expense)
        rent = by["U5"]["suggestion"]
        assert rent["source"] == "zoho" and rent["score"] == 90 and not rent["salary"] and by["U5"]["account_id"] == ledgers["Rent Expense"]
        # own transfer: HDFC -> ICICI; the ICICI side is to be skipped
        assert by["T9"]["suggestion"]["source"] == "own_transfer" and by["T9"]["category"] == "transfer_out"
        assert by["T9"]["account_id"] == ledgers["ICICI Current"]
        assert by["U1"]["suggestion"]["flags"] and by["U1"]["category"] is None

        # post the TDS receipt, the rent and Suresh's salary: each from its own bank
        assert c.post(f"/api/bank-matches/{tds['id']}/accept", headers=admin).status_code == 200
        for z in ("U5", "U4", "T9"):
            assert c.post(f"/api/bank-lines/{by[z]['id']}/approve", headers=admin).status_code == 200
        pv = c.get(f"/api/bank-sessions/{sid}/zoho-preview", headers=admin).json()
        assert pv["ready"] == 4, pv
        refs = [i["ref"] for i in pv["items"] if not i["problem"]]
        assert c.post(f"/api/bank-sessions/{sid}/zoho-post", headers=admin, json={"refs": refs}).json()["posted"] == 4
        (cp,) = [x for x in zoho.posts("/U6/categorize/customerpayments")]
        assert (cp[3]["amount"], cp[3]["tax_amount_withheld"], cp[3]["account_id"]) == (23200.0, 400.0, "B2")
        assert cp[3]["invoices"] == [{"invoice_id": "I2", "amount_applied": 23600.0}]
        (rx,) = zoho.posts("/U5/categorize/expenses")
        assert (rx[3]["account_id"], rx[3]["paid_through_account_id"]) == ("A6", "B2")
        (tx,) = [x for x in zoho.posts("/T9/categorize") if x[1].endswith("/T9/categorize")]
        assert (tx[3]["transaction_type"], tx[3]["from_account_id"], tx[3]["to_account_id"]) == ("transfer_fund", "B1", "B2")
        # the sheets name each line's own bank
        ex = c.get(f"/api/bank-sessions/{sid}/export-preview", headers=admin).json()
        assert ex["bank_account"] == "All bank accounts"

        # settings: staff can't change them; with no salary accounts chosen, nothing is a salary
        assert c.put(f"/api/orgs/{o}/banking-settings", headers=staff, json={"salary_account_ids": []}).status_code == 403
        st = c.put(f"/api/orgs/{o}/banking-settings", headers=admin, json={"salary_account_ids": [], "history_months": 6}).json()
        assert st["salary_account_ids"] == [] and st["salary_chosen"] and st["history_months"] == 6
        rv = c.get(f"/api/bank-sessions/{sid}/review", headers=admin).json()
        after = {l["zoho_id"]: l for l in rv["lines"]}
        assert not after["U2"]["suggestion"]["salary"]
        assert after["U1"]["suggestion"]["flags"]  # still the other side of the transfer, now that the HDFC line is posted
        st = c.put(f"/api/orgs/{o}/banking-settings", headers=admin, json={"salary_account_ids": None}).json()
        assert st["salary_account_ids"] == [ledgers["Salaries and Employee Wages"]] and not st["salary_chosen"]
        # read again on request: a job, nothing doubled
        j = c.post(f"/api/orgs/{o}/banking-history/read", headers=staff).json()["job_id"]
        job = wait_job(c, admin, j)
        assert job["status"] == "done" and job["result"]["added"] == 0 and job["result"]["updated"] == 8, job
        # a second session within the week doesn't read the history again
        n = len([x for x in zoho.calls if x[2].get("filter_by") == "Status.All"])
        r = c.post(f"/api/clients/{cid}/bank-sessions/zoho", headers=admin, json={"org_id": o})
        assert wait(c, admin, f"/api/bank-sessions/{r.json()['id']}")["status"] == "ready"
        assert len([x for x in zoho.calls if x[2].get("filter_by") == "Status.All"]) == n
    finally:
        zoho.extra_banks, zoho.extra_accounts, zoho.more_invoices, zoho.uncat, zoho.booked, zoho.expenses = [], [], [], {}, {}, []


def wait_job(c, h, jid):
    for _ in range(600):
        j = c.get(f"/api/jobs/{jid}", headers=h).json()
        if j["status"] in ("done", "failed"):
            return j
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def test_disconnect(c, admin, org, zoho):
    o = org["org"]
    ov = c.delete("/api/admin/zoho", headers=admin).json()
    assert ov["login"] is None and ov["logins"] == [] and zoho.posts("/oauth/v2/token/revoke")
    # links stay, but nothing can be read until someone signs in again
    assert c.get(f"/api/orgs/{o}/zoho", headers=admin).json()["status"] == "signin_needed"
    assert c.post(f"/api/orgs/{o}/zoho/sync", headers=admin).status_code == 502


def test_hsn_codes_and_map():
    from types import SimpleNamespace as NS

    from app.bills.hsn import find_codes, suggest

    lines = ["Shop 4, MG Road, Bengaluru 560001", "Sl Description          HSN/SAC   Qty  Amount",
             "1  Laptop repair          998719    1    1500.00", "2  Toner                 84439959  2    2400.00",
             "Total 3900.00", "Bank: HDFC 560002"]
    assert find_codes(lines) == ["998719", "84439959"]
    assert find_codes(["Professional fees for October", "SAC: 998221", "Amount 5000"]) == ["998221"]
    accs = [NS(id=1, name="Repairs and Maintenance", is_active=True), NS(id=2, name="Legal & Professional Charges", is_active=True)]
    assert suggest(["998719"], accs)[0].id == 1
    assert suggest(["998221"], accs)[0].id == 2  # by the stem when the exact name isn't in the chart
    assert suggest(["997212"], accs) is None  # rent: no such account, so no guess


def test_zoho_bank_direction():
    from app.zoho.sync import is_deposit

    assert is_deposit({"debit_or_credit": "debit"}) and not is_deposit({"debit_or_credit": "credit"})
    assert is_deposit({"transaction_type": "deposit", "debit_or_credit": "credit"})  # the type wins when Zoho gives one
    assert not is_deposit({"transaction_type": "withdrawal", "debit_or_credit": "debit"})


def test_staff_cannot_link_unlink_or_change_books(c, staff, org):
    # Linking, unlinking and moving books are firm-admin only (Connect); staff sync from the Clients page.
    o = org["org"]
    assert c.post("/api/admin/zoho/links", headers=staff, json={"zoho_org_id": "1", "org_id": o}).status_code == 403
    assert c.delete(f"/api/admin/zoho/links/{o}", headers=staff).status_code == 403
    assert c.put(f"/api/admin/orgs/{o}/books", headers=staff, json={"provider": "tally"}).status_code == 403
    assert c.get("/api/admin/clients", headers=staff).status_code == 403
    assert c.get("/api/admin/users", headers=staff).status_code == 403
    cid = org["client"]
    assert c.post("/api/admin/clients", headers=staff, json={"name": "X"}).status_code == 403
    assert c.put(f"/api/clients/{cid}/gstin", headers=staff, json={"gstin": "29AAAAA0000A1Z5"}).status_code == 403
    assert c.post(f"/api/admin/clients/{cid}/delete", headers=staff, json={"confirm_name": "Test Co (app)"}).status_code == 403
    assert c.get(f"/api/orgs/{o}/zoho", headers=staff).status_code == 200
