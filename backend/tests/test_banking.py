"""Banking: narration reading, suggestions, and the API flow from Zoho uncategorized lines to import sheets."""

import io
import time
from types import SimpleNamespace as NS

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.banking.narration import read_narration
from app.banking.suggest import suggest
from app.main import app

PW = "ChangeMe-2026!"


# ---- pure ------------------------------------------------------------------------------
@pytest.mark.parametrize("text,channel,party,ref", [
    ("UPI-RAMESH KUMAR-ramesh@okicici-ICIC0001234-412345678901-PAYMENT", "UPI", "RAMESH KUMAR", "ramesh@okicici"),
    ("TO TRANSFER-UPI/DR/412345678901/RAMESH K/HDFC/ramesh@ok/Pay--", "UPI", "RAMESH K", "ramesh@ok"),
    ("NEFT CR-HDFC0000123-ACME TRADING PVT LTD-HORIZON TECH-N123232323232", "NEFT", "ACME TRADING PVT LTD", "N123232323232"),
    ("IMPS-412345678901-RAMESH KUMAR-HDFC-xxxxx1234-PAYMENT", "IMPS", "RAMESH KUMAR", "412345678901"),
    ("RTGS CR-SBIN0000001-BIG BUYER LTD-HORIZON-SBINR52026112900012345", "RTGS", "BIG BUYER LTD", "SBINR52026112900012345"),
    ("SMS CHARGES FOR OCT 2026", "CHARGES", None, None),
])
def test_read_narration(text, channel, party, ref):
    n = read_narration(text)
    assert (n.channel, n.party, n.party_ref) == (channel, party, ref)


def _acc(i, name):
    return NS(id=i, name=name, is_active=True)


def test_suggest_layers():
    accounts = [_acc(1, "Bank Fees and Charges"), _acc(2, "Salaries and Employee Wages"), _acc(3, "Paytm - TBDS")]
    line = lambda text, d="DR", party=None: NS(narration=text, direction=d, party=party)
    s = suggest(line("SMS CHARGES FOR OCT"), rules=[], history={}, accounts=accounts)
    assert (s.category, s.account_id, s.source, s.score) == ("expense", 1, "keyword", 75)
    s = suggest(line("PAYTM PAYMENTS SERVICES SETTLEMENT", "CR"), rules=[], history={}, accounts=accounts)
    assert (s.category, s.account_id, s.source) == ("transfer_in", 3, "gateway")
    rule = NS(id=9, pattern="SALARY", direction="DR", category="expense", account_id=2, contact=None, is_active=True)
    s = suggest(line("SALARY OCT SURESH"), rules=[rule], history={}, accounts=accounts)
    assert (s.source, s.score, s.rule_id) == ("rule", 95, 9)
    # A rule for money out never applies to money in
    assert suggest(line("SALARY REFUND", "CR"), rules=[rule], history={}, accounts=accounts) is None
    # Keyword without the account in the chart of accounts: type proposed, account left to the user
    s = suggest(line("BESCOM ELECTRICITY BILL"), rules=[], history={}, accounts=accounts)
    assert (s.category, s.account_id, s.score) == ("expense", None, 50)


# ---- API -------------------------------------------------------------------------------
COA = """Account ID,Account Name,Account Code,Description,Account Type,Account Status,Currency,Parent Account
2001,HDFC Current A/c,,,Bank,Active,INR,
2002,Paytm - TBDS,,,Bank,Active,INR,
2003,Undeposited Funds,,,Cash,Active,INR,
2010,Bank Fees and Charges,,,Expense,Active,INR,
2011,Salaries and Employee Wages,,,Expense,Active,INR,
2012,Rent Expense,,,Expense,Active,INR,
2013,Interest Income,,,Other Income,Active,INR,
2014,Sales,,,Income,Active,INR,
"""
# Zoho Banking export of one bank account; the categorized line must be ignored.
ZOHO_BANK = """Date,Reference Number,Description,Withdrawals,Deposits,Status
05/10/2026,,NEFT CR-HDFC0000123-ACME TRADING PVT LTD-HORIZON-N1234567890 INV-101,,11800,Uncategorized
06/10/2026,,UPI-BIG BUYER-big@okhdfc-HDFC0000001-412345678901-PAY,,5000,Uncategorized
07/10/2026,,NEFT DR-ICIC0000001-SHREE RENTALS-NETBANK-N305261234567-OCT RENT,25000,,Uncategorized
08/10/2026,,SMS CHARGES FOR SEP 2026,17.70,,Uncategorized
10/10/2026,,CREDIT INTEREST CAPITALISED,,412,Uncategorized
15/10/2026,,SALARY OCT SURESH,30000,,Uncategorized
16/10/2026,,SALARY OCT RAMESH,28000,,Uncategorized
20/10/2026,,PAYTM PAYMENTS SERVICES SETTLEMENT,,9800,Uncategorized
21/10/2026,,ALREADY DONE,100,,Categorized
"""
INVOICES = """Invoice Date,Invoice Number,Customer Name,Total,Balance,Invoice Status
2026-09-28,INV-101,Acme Trading Pvt Ltd,11800,11800,Sent
2026-09-20,INV-102,Big Buyer,5000,5000,Overdue
2026-09-21,INV-103,Someone Else,7000,7000,Sent
2026-09-01,INV-099,Paid Customer,5000,0,Paid
"""
BILLS = """Bill Date,Bill Number,Vendor Name,Total,Balance,Bill Status
2026-10-01,SR/OCT/26,Shree Rentals,25000,25000,Open
"""


@pytest.fixture(scope="module")
def c():
    return TestClient(app)


def login(c, email):
    r = c.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def admin(c):
    return login(c, "admin@sreshta.local")


@pytest.fixture(scope="module")
def staff(c):
    return login(c, "staff@sreshta.local")


@pytest.fixture(scope="module")
def ctx(c, admin):
    me = c.get("/api/auth/me", headers=admin).json()
    (cl,) = [x for x in me["clients"] if x["name"] == "Horizon Tech Trading LLP"]
    org_id = cl["orgs"][0]["id"]
    # Chart of accounts: HDFC becomes a Deposit To / Paid Through account, everything becomes the ledger list.
    url = f"/api/admin/orgs/{org_id}/deposit-accounts"
    prev = c.post(f"{url}/chart-of-accounts", headers=admin, files={"file": ("coa.csv", COA.encode(), "text/csv")}).json()
    r = c.post(f"{url}/import", headers=admin, json={"upload_id": prev["upload_id"], "names": ["HDFC Current A/c"]})
    assert r.status_code == 200, r.text
    assert r.json()["ledger_accounts"]["total"] == 8
    deps = {d["name"]: d["id"] for d in c.get(url, headers=admin).json()}
    ledgers = {a["name"]: a["id"] for a in c.get(f"/api/admin/orgs/{org_id}/ledger-accounts", headers=admin).json()}
    profiles = {p["key"]: p["id"] for p in c.get("/api/profiles", headers=admin, params={"client_id": cl["id"]}).json()}
    return {"client": cl["id"], "org": org_id, "bank": deps["HDFC Current A/c"], "ledgers": ledgers, "profiles": profiles}


def wait_ready(c, h, sid):
    for _ in range(100):
        s = c.get(f"/api/bank-sessions/{sid}", headers=h).json()
        if s["status"] in ("ready", "failed"):
            return s
        time.sleep(0.1)
    raise AssertionError("session did not finish")


@pytest.fixture(scope="module")
def session(c, admin, ctx):
    files = [("files", (n, d.encode(), "text/csv")) for n, d in (("bank.csv", ZOHO_BANK), ("inv.csv", INVOICES), ("bills.csv", BILLS))]
    ups = {u["filename"]: u["id"] for u in c.post(f"/api/clients/{ctx['client']}/uploads", headers=admin, files=files).json()}
    p = ctx["profiles"]
    body = {"name": "HDFC Oct 2026", "org_id": ctx["org"], "bank_account_id": ctx["bank"],
            "statement_upload_id": ups["bank.csv"], "statement_profile_id": p["zoho_bank_transactions"],
            "invoices_upload_id": ups["inv.csv"], "invoices_profile_id": p["zoho_open_invoices"],
            "bills_upload_id": ups["bills.csv"], "bills_profile_id": p["zoho_open_bills"]}
    # The bank account is mandatory and must be the org's own
    assert c.post(f"/api/clients/{ctx['client']}/bank-sessions", headers=admin, json={**body, "bank_account_id": 99999}).status_code == 400
    # A layout of the wrong kind is refused
    assert c.post(f"/api/clients/{ctx['client']}/bank-sessions", headers=admin,
                  json={**body, "statement_profile_id": p["zoho_open_invoices"]}).status_code == 400
    r = c.post(f"/api/clients/{ctx['client']}/bank-sessions", headers=admin, json=body)
    assert r.status_code == 200, r.text
    s = wait_ready(c, admin, r.json()["id"])
    assert s["status"] == "ready", s
    return s["id"]


def test_load_match_and_suggest(c, admin, ctx, session):
    rv = c.get(f"/api/bank-sessions/{session}/review", headers=admin).json()
    assert rv["session"]["stats"]["load"]["lines"] == 8  # categorized line skipped
    assert rv["session"]["stats"]["load"]["open_invoices"] == 3  # paid invoice skipped
    by_doc = {m["items"][0]["number"]: m for m in rv["matches"]}
    assert set(by_doc) == {"INV-101", "INV-102", "SR/OCT/26"}
    assert by_doc["INV-101"]["confidence"] == "high" and "invoice INV-101" in by_doc["INV-101"]["reason"]
    assert by_doc["SR/OCT/26"]["kind"] == "BILL"
    lines = {l["narration"][:12]: l for l in rv["lines"]}
    assert set(lines) == {"SMS CHARGES ", "CREDIT INTER", "SALARY OCT S", "SALARY OCT R", "PAYTM PAYMEN"}
    L = ctx["ledgers"]
    assert lines["SMS CHARGES "]["account_id"] == L["Bank Fees and Charges"]
    assert lines["CREDIT INTER"]["category"] == "other_income" and lines["CREDIT INTER"]["account_id"] == L["Interest Income"]
    assert lines["PAYTM PAYMEN"]["category"] == "transfer_in" and lines["PAYTM PAYMEN"]["account_id"] == L["Paytm - TBDS"]
    assert lines["SALARY OCT S"]["suggestion"]["score"] == 75


def test_rules_permissions_and_export(c, admin, staff, ctx, session):
    rv = c.get(f"/api/bank-sessions/{session}/review", headers=admin).json()
    lines = {l["narration"][:12]: l for l in rv["lines"]}
    L = ctx["ledgers"]
    sal1, sal2 = lines["SALARY OCT S"], lines["SALARY OCT R"]

    # Staff prepares: maps a line and saves a rule; the other salary line picks the rule up at once.
    r = c.put(f"/api/bank-lines/{sal1['id']}", headers=staff,
              json={"category": "expense", "account_id": L["Salaries and Employee Wages"], "remember": "SALARY"})
    assert r.status_code == 200, r.text
    assert r.json()["resuggested"] == 1
    rv = c.get(f"/api/bank-sessions/{session}/review", headers=admin).json()
    sal2 = next(l for l in rv["lines"] if l["id"] == sal2["id"])
    assert sal2["suggestion"]["source"] == "rule" and sal2["suggestion"]["score"] == 95
    # Saving the same text again updates the rule instead of adding a second one
    r = c.put(f"/api/bank-lines/{sal1['id']}", headers=staff,
              json={"category": "expense", "account_id": L["Salaries and Employee Wages"], "remember": "salary"})
    assert r.status_code == 200 and r.json()["rule"] == c.get(f"/api/clients/{ctx['client']}/bank-rules", headers=staff, params={"org_id": ctx["org"]}).json()[0]["id"]
    # Wrong direction or an inactive / foreign account is refused
    assert c.put(f"/api/bank-lines/{sal1['id']}", headers=staff, json={"category": "other_income", "account_id": L["Interest Income"]}).status_code == 400
    # ...and staff cannot approve or export
    assert c.post(f"/api/bank-lines/{sal1['id']}/approve", headers=staff).status_code == 403
    assert c.post(f"/api/bank-sessions/{session}/export", headers=staff, json={"kind": "expenses"}).status_code == 403
    c.post(f"/api/bank-sessions/{session}/unlock", headers=staff)

    # Admin: bulk approve takes only the rule-backed line (score 95); the rest one by one.
    r = c.post(f"/api/bank-sessions/{session}/bulk-approve", headers=admin, json={"min_score": 90})
    assert r.status_code == 423 or r.json()["approved"] == 1
    if r.status_code == 423:  # staff still holds the edit lock
        pytest.fail("edit lock not released")
    for l in rv["lines"]:
        if l["status"] == "open" and l["id"] != sal2["id"]:
            assert c.post(f"/api/bank-lines/{l['id']}/approve", headers=admin).status_code == 200
    assert c.post(f"/api/bank-sessions/{session}/bulk-accept", headers=admin, json={"min_score": 1}).json()["accepted"] == 3

    prev = c.get(f"/api/bank-sessions/{session}/export-preview", headers=admin).json()["sheets"]
    assert {k: v["count"] for k, v in prev.items()} == {"customer_payments": 2, "vendor_payments": 1, "expenses": 3, "journals": 2}
    assert not any(v["problems"] for v in prev.values())
    j = prev["journals"]["rows"]
    assert len(j) == 4 and j[0]["Account"] == "HDFC Current A/c" and j[0]["Debit"] == 412.0

    for kind in ("customer_payments", "vendor_payments", "expenses", "journals"):
        r = c.post(f"/api/bank-sessions/{session}/export", headers=admin, json={"kind": kind})
        assert r.status_code == 200, r.text
        # Exported once only
        assert c.post(f"/api/bank-sessions/{session}/export", headers=admin, json={"kind": kind}).status_code == 400
    exports = c.get(f"/api/bank-sessions/{session}/exports", headers=admin).json()
    vp = next(e for e in exports if e["kind"] == "vendor_payments")
    wb = openpyxl.load_workbook(io.BytesIO(c.get(f"/api/bank-exports/{vp['id']}/download", headers=admin).content))
    rows = list(wb.active.iter_rows(values_only=True))
    assert rows[0][:5] == ("Payment Number", "Date", "Vendor Name", "Payment Mode", "Paid Through")
    assert rows[1][2:5] == ("Shree Rentals", "Bank Transfer", "HDFC Current A/c") and rows[1][8] == "SR/OCT/26"
    # Exported lines are frozen
    assert c.put(f"/api/bank-lines/{sal1['id']}", headers=admin, json={"category": "expense", "account_id": L["Rent Expense"]}).status_code == 409
    rules = c.get(f"/api/clients/{ctx['client']}/bank-rules", headers=admin, params={"org_id": ctx["org"]}).json()
    assert [(r["pattern"], r["hits"]) for r in rules] == [("SALARY", 1)]
    acts = {e["action"] for e in c.get("/api/audit", headers=admin, params={"limit": 200}).json()["events"]}
    assert {"bank.create", "bank.run", "bank_rule.create", "bank_line.approve", "bank_match.accepted", "bank.export"} <= acts


def test_tds_share_and_short_receipts():
    from datetime import date
    from decimal import Decimal as D
    from types import SimpleNamespace as NS

    from app.banking.service import tds_matches, tds_share

    assert tds_share(D("1000"), D("11800")) == (D("0.10"), D("0.18"))  # 10% on 10,000 before 18% GST
    assert tds_share(D("100"), D("10000")) == (D("0.01"), D(0))  # 1% on the whole value
    assert tds_share(D("333"), D("10000")) is None
    inv = lambda i, party, amt: NS(id=i, party=party, amount=D(amt), total=D(amt), date=date(2026, 11, 1))
    line = lambda i, party, amt: NS(id=i, party=party, amount=D(amt), date=date(2026, 11, 20))
    # one invoice fits: proposed; two fit, one is the same party: that one
    (m,) = tds_matches([line(1, "Gamma Ltd", "10800")], [inv(1, "Gamma Ltd", "11800")])
    assert m[2] == D("1000") and m[4]
    (m,) = tds_matches([line(1, "Gamma Ltd", "10800")], [inv(1, "Delta", "11800"), inv(2, "Gamma Limited", "11800")])
    assert m[1].id == 2
    # two fit and neither is the party: nothing guessed
    assert tds_matches([line(1, "Zeta", "10800")], [inv(1, "Delta", "11800"), inv(2, "Gamma", "11800")]) == []


def test_rupees():
    from app.banking.suggest import _money

    assert (_money(123456.5), _money(45000), _money(999)) == ("₹1,23,456.50", "₹45,000", "₹999")
