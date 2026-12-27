"""End-to-end API flow on small synthetic files, plus permission, isolation and audit checks."""

import io
import time

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.main import app

PW = "ChangeMe-2026!"

BILLING = """Date,Invoice No,Customer Name,Invoice Amt,UPI TBDS,Card,Cash
01-10-2026,INV-D-1,Mr. Ravi Kumar,1000,1000,,
01-10-2026,INV-D-2,Ms. Anita Rao,2500,,2500,
01-10-2026,INV-D-3,Mr. Paid Already,700,700,,
02-10-2026,INV-D-4,Mr. Chethan Kumar,174800,,174800,
02-10-2026,INV-D-5,Mr. Renumbered Person,3300,3300,,
02-10-2026,INV-D-6,Mr. Cash Only,900,,,900
"""
PAYTM = """Settlement Date,Payer Name,Amount Received,Transaction ID
02-Oct-26,RAVI K,1000,T1
02-Oct-26,************4421,2500,T2
02-Oct-26,PAID A,700,T3
03-Oct-26,************5361,140000,T4
03-Oct-26,************0012,34800,T5
03-Oct-26,RENUMBERED P,3300,T6
03-Oct-26,STRANGER X,999,T7
"""
ZOHO = """Invoice Date,Invoice Number,Customer Name,Total,Balance,Invoice Status
2026-10-01,INV-D-1,Mr. Ravi Kumar,1000,1000,Sent
2026-10-01,INV-D-2,Ms. Anita Rao,2500,2500,Overdue
2026-10-01,INV-D-3,Mr. Paid Already,700,0,Paid
2026-10-02,INV-D-4,Mr. Chethan Kumar H S,174800,174800,Sent
2026-10-02,INV-D-9,Mr. Renumbered Person,3300,3300,Sent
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
def horizon(c, admin):
    me = c.get("/api/auth/me", headers=admin).json()
    (cl,) = [x for x in me["clients"] if x["name"] == "Horizon Tech Trading LLP"]
    return cl


def ids(c, h, client_id=None):
    q = {"client_id": client_id} if client_id else {}
    profiles = {p["key"]: p["id"] for p in c.get("/api/profiles", headers=h, params=q).json()}
    rules = {r["key"]: r["id"] for r in c.get("/api/rulesets", headers=h, params=q).json()}
    return profiles, rules


def deposit_accounts(c, h, org_id):
    return {d["name"]: d["id"] for d in c.get(f"/api/admin/orgs/{org_id}/deposit-accounts", headers=h).json()}


def wait_ready(c, h, sid):
    for _ in range(100):
        s = c.get(f"/api/reco-sessions/{sid}", headers=h).json()
        if s["status"] in ("ready", "failed"):
            return s
        time.sleep(0.1)
    return s


@pytest.fixture(scope="module")
def session(c, admin, horizon):
    files = [("files", (n, data.encode(), "text/csv")) for n, data in
             (("billing.csv", BILLING), ("paytm.csv", PAYTM), ("zoho.csv", ZOHO))]
    ups = c.post(f"/api/clients/{horizon['id']}/uploads", headers=admin, files=files).json()
    up = {u["filename"]: u["id"] for u in ups}
    profiles, rules = ids(c, admin, horizon["id"])
    org_id = horizon["orgs"][0]["id"]
    body = {
        "name": "Oct 2026 TBDS", "org_id": horizon["orgs"][0]["id"],
        "left_upload_id": up["billing.csv"], "left_profile_id": profiles["horizon_daily_billing"],
        "right_upload_id": up["paytm.csv"], "right_profile_id": profiles["horizon_paytm"],
        "zoho_upload_id": up["zoho.csv"], "zoho_profile_id": profiles["zoho_invoice_export"],
        "ruleset_id": rules["horizon_paytm"],
    }
    # Deposit To is mandatory and must come from the org's own list
    assert c.post(f"/api/clients/{horizon['id']}/reco-sessions", headers=admin, json=body).status_code == 400
    assert c.post(f"/api/clients/{horizon['id']}/reco-sessions", headers=admin, json={**body, "deposit_account_id": 99999}).status_code == 400
    body["deposit_account_id"] = deposit_accounts(c, admin, org_id)["Paytm - TBDS"]
    r = c.post(f"/api/clients/{horizon['id']}/reco-sessions", headers=admin, json=body)
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    for _ in range(100):
        s = c.get(f"/api/reco-sessions/{sid}", headers=admin).json()
        if s["status"] in ("ready", "failed"):
            break
        time.sleep(0.1)
    assert s["status"] == "ready", s
    return sid


def test_builtins_are_generic_and_client_settings_stay_with_the_client(c, admin, horizon):
    builtin = c.get("/api/profiles", headers=admin).json()
    assert builtin and not any("horizon" in (p["name"] + p["key"]).lower() for p in builtin)
    assert not any("horizon" in r["name"].lower() for r in c.get("/api/rulesets", headers=admin).json())
    scoped, rules = ids(c, admin, horizon["id"])
    assert "horizon_daily_billing" in scoped and "horizon_paytm" in rules


def test_type_b_open_invoices_by_reference(c, admin, horizon):
    zoho_open = (
        "Invoice Date,Invoice Number,Customer Name,Total,Balance,Invoice Status,Reference#\n"
        "2026-10-05,INV-B-1,General customer,1500,1500,Sent,432198765012\n"
        "2026-10-05,INV-B-2,Mr. Card Payer,2500,2500,Sent,601260\n"
        "2026-10-05,INV-B-3,Mr. Paid,900,0,Paid,432100000000\n"
        "2026-10-05,INV-B-4,Ms. Part Paid,5000,2000,Partially Paid,\n"
    )
    stmt = (
        "Settlement Date,Payer Name,Amount Received,Transaction ID\n"
        "06-Oct-26,SOMEONE,1500,999999999999\n"
        "08-Oct-26,GEN C,1500,432198765012\n"
        "06-Oct-26,************1260,2500,R1\n"
        "06-Oct-26,PART P,2000,R2\n"
    )
    files = [("files", ("zoho_open.csv", zoho_open.encode(), "text/csv")), ("files", ("stmt.csv", stmt.encode(), "text/csv"))]
    up = {u["filename"]: u["id"] for u in c.post(f"/api/clients/{horizon['id']}/uploads", headers=admin, files=files).json()}
    profiles, rules = ids(c, admin, horizon["id"])
    org_id = horizon["orgs"][0]["id"]
    body = {
        "name": "Type B", "org_id": org_id, "input_type": "B",
        "left_upload_id": up["zoho_open.csv"], "left_profile_id": profiles["zoho_open_invoices"],
        "right_upload_id": up["stmt.csv"], "right_profile_id": profiles["payment_statement"],
        "ruleset_id": rules["open_invoices_by_reference"], "deposit_account_id": deposit_accounts(c, admin, org_id)["Paytm - YMS-B"],
    }
    r = c.post(f"/api/clients/{horizon['id']}/reco-sessions", headers=admin, json=body)
    assert r.status_code == 200, r.text
    s = wait_ready(c, admin, r.json()["id"])
    assert s["status"] == "ready", s
    rv = c.get(f"/api/reco-sessions/{s['id']}/review", headers=admin).json()
    got = {m["left"][0]["reference"]: (m["right"][0]["reference"], m["pass"], m["confidence"]) for m in rv["matches"]}
    assert got["INV-B-1"] == ("432198765012", "reference", "high")  # transaction ID wins over the same-amount line on T+1
    assert got["INV-B-2"] == ("R1", "reference", "high")  # card 601260 -> masked ...1260
    assert got["INV-B-4"][0] == "R2"  # matched on the balance due, by amount
    assert "INV-B-3" not in got  # paid invoices are not in the open list
    assert {x["reference"] for x in rv["unmatched_right"]} == {"999999999999"}
    assert rv["session"]["deposit_to"] == "Paytm - YMS-B"


COA = """Account ID,Account Name,Account Code,Description,Account Type,Account Status,Currency,Parent Account
1001,HDFC Current A/c,,,Bank,Active,INR,
1002,Paytm - TBDS,,,Bank,Active,INR,
1003,Undeposited Funds,,,Cash,Active,INR,
1004,Old SBI A/c,,,Bank,Inactive,INR,
1005,TDS Receivable,,,Other Current Asset,Active,INR,
1006,Razorpay Clearing,,,Payment Clearing Account,Active,INR,
1007,Sales,,,Income,Active,INR,
1008,Office Rent,,,Expense,Active,INR,
"""


def test_deposit_to_from_chart_of_accounts(c, admin, staff, horizon):
    org_id = horizon["orgs"][0]["id"]
    url = f"/api/admin/orgs/{org_id}/deposit-accounts"
    up = lambda h, data=COA: c.post(f"{url}/chart-of-accounts", headers=h, files={"file": ("Chart_of_Accounts.csv", data.encode(), "text/csv")})
    assert up(staff).status_code == 403
    assert up(admin, "Name,Amount\nx,1\n").status_code == 400

    r = up(admin)
    assert r.status_code == 200, r.text
    prev = r.json()
    rows = {a["name"]: a for a in prev["accounts"]}
    # Only types Zoho accepts as Deposit To; income and expense accounts are left out
    assert set(rows) == {"HDFC Current A/c", "Paytm - TBDS", "Undeposited Funds", "Old SBI A/c", "TDS Receivable", "Razorpay Clearing"}
    assert rows["HDFC Current A/c"]["suggested"] and rows["Undeposited Funds"]["suggested"] and rows["Razorpay Clearing"]["suggested"]
    assert not rows["TDS Receivable"]["suggested"]  # other current asset: shown, not ticked
    assert not rows["Old SBI A/c"]["suggested"] and not rows["Old SBI A/c"]["active_in_zoho"]
    assert rows["Paytm - TBDS"]["already_listed"] and not rows["Paytm - TBDS"]["suggested"]

    # Names must come from the file, never typed
    bad = c.post(f"{url}/import", headers=admin, json={"upload_id": prev["upload_id"], "names": ["HDFC Current A/c", "Typo Bank"]})
    assert bad.status_code == 400 and "Typo Bank" in bad.text
    assert c.post(f"{url}/import", headers=staff, json={"upload_id": prev["upload_id"], "names": ["HDFC Current A/c"]}).status_code == 403

    r = c.post(f"{url}/import", headers=admin, json={"upload_id": prev["upload_id"], "names": ["HDFC Current A/c", "Undeposited Funds"]})
    assert r.status_code == 200, r.text
    assert {k: r.json()[k] for k in ("added", "updated")} == {"added": ["HDFC Current A/c", "Undeposited Funds"], "updated": ["Paytm - TBDS"]}
    listed = {d["name"]: d for d in c.get(url, headers=admin).json()}
    assert listed["HDFC Current A/c"]["external_account_id"] == "1001" and listed["HDFC Current A/c"]["account_type"] == "Bank"
    assert listed["Paytm - TBDS"]["external_account_id"] == "1002"
    assert "TDS Receivable" not in listed

    # Importing again changes nothing
    assert c.post(f"{url}/import", headers=admin, json={"upload_id": prev["upload_id"], "names": ["HDFC Current A/c"]}).json()["added"] == []
    acts = [e["action"] for e in c.get("/api/audit", headers=admin, params={"entity_type": "org"}).json()["events"]]
    assert "deposit_account.import" in acts


def test_login_wrong_password(c):
    assert c.post("/api/auth/login", json={"email": "admin@sreshta.local", "password": "nope"}).status_code == 401


def test_branding_public(c):
    assert c.get("/api/branding", params={"firm": "sreshta"}).json()["name"] == "Sreshta Business Finance Advisory LLP"


def test_sister_firm_on_the_login_page(c, admin):
    def set_to(name, logo):
        assert c.patch("/api/admin/firm", headers=admin, json={"sister_name": name, "sister_logo_url": logo}).status_code == 200
        return c.get("/api/branding", params={"firm": "sreshta"}).json()["sister"]

    assert set_to(" Test & Co ", "/brand/x.png") == {"name": "Test & Co", "logo_url": "/brand/x.png"}
    assert c.get("/api/auth/me", headers=admin).json()["firm"]["sister"] == {"name": "Test & Co", "logo_url": "/brand/x.png"}
    assert set_to("Test & Co", "") == {"name": "Test & Co", "logo_url": None}
    assert set_to("", "") is None
    assert c.get("/api/branding", params={"firm": "nobody"}).json()["sister"] is None


def test_review_contents(c, admin, session):
    rv = c.get(f"/api/reco-sessions/{session}/review", headers=admin).json()
    by_ref = {}
    for m in rv["matches"]:
        for l in m["left"]:
            by_ref[l["reference"]] = m
    assert by_ref["INV-D-1"]["confidence"] == "high"
    assert by_ref["INV-D-4"]["kind"] == "split"
    m5 = by_ref["INV-D-5"]
    assert m5["left"][0]["target_reference"] == "INV-D-9"  # re-numbered in Zoho
    assert [x["reference"] for x in rv["excluded_left"]] == ["INV-D-3"]  # already paid in Zoho
    assert [x["reference"] for x in rv["unmatched_right"]] == ["T3", "T7"]
    assert "INV-D-6" not in {x["reference"] for x in rv["unmatched_left"]}  # cash leg is not part of this reco


def test_staff_can_view_but_not_approve_or_export(c, staff, session):
    rv = c.get(f"/api/reco-sessions/{session}/review", headers=staff)
    assert rv.status_code == 200
    mid = rv.json()["matches"][0]["id"]
    assert c.post(f"/api/matches/{mid}/accept", headers=staff).status_code == 403
    assert c.post(f"/api/reco-sessions/{session}/export", headers=staff, json={"format": "xlsx"}).status_code == 403


def test_edit_lock(c, admin, staff, session):
    rv = c.get(f"/api/reco-sessions/{session}/review", headers=admin).json()
    m = rv["matches"][-1]
    assert c.post(f"/api/matches/{m['id']}/note", headers=admin, json={"note": "checking"}).status_code == 200
    # admin now holds the lock, staff (who may prepare) is refused while it is held
    assert c.post(f"/api/matches/{m['id']}/note", headers=staff, json={"note": "x"}).status_code == 423
    c.post(f"/api/reco-sessions/{session}/unlock", headers=admin)
    assert c.post(f"/api/matches/{m['id']}/note", headers=staff, json={"note": "x"}).status_code == 200
    c.post(f"/api/reco-sessions/{session}/unlock", headers=staff)


def test_accept_export_and_no_double_export(c, admin, session):
    r = c.post(f"/api/reco-sessions/{session}/bulk-accept", headers=admin, json={"min_score": 1})
    assert r.json()["accepted"] == 4
    prev = c.get(f"/api/reco-sessions/{session}/export-preview", headers=admin).json()
    assert prev["problems"] == []
    r = c.post(f"/api/reco-sessions/{session}/export", headers=admin, json={"format": "xlsx"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["rows"] == 5 and float(out["total"]) == 1000 + 2500 + 174800 + 3300  # split = 2 payment rows
    data = c.get(f"/api/exports/{out['id']}/download", headers=admin).content
    ws = openpyxl.load_workbook(io.BytesIO(data)).active
    rows = list(ws.iter_rows(values_only=True))
    hdr = rows[0]
    recs = [dict(zip(hdr, r)) for r in rows[1:]]
    renum = next(r for r in recs if r["Amount"] == 3300)
    assert renum["Invoice Number"] == "INV-D-9" and renum["Customer Name"] == "Mr. Renumbered Person"
    assert {r["Deposit To"] for r in recs} == {"Paytm - TBDS"}
    assert {r["Payment Mode"] for r in recs} == {"UPI", "Credit Card"}
    # second export has nothing left
    assert c.post(f"/api/reco-sessions/{session}/export", headers=admin, json={"format": "xlsx"}).status_code == 400
    # exported matches are frozen
    mid = c.get(f"/api/reco-sessions/{session}/review", headers=admin).json()["matches"][0]["id"]
    assert c.post(f"/api/matches/{mid}/reject", headers=admin).status_code == 409


def test_manual_match(c, admin, session):
    rv = c.get(f"/api/reco-sessions/{session}/review", headers=admin).json()
    # nothing left on the left; pairing a receipt with an already-matched leg is refused
    leg = rv["matches"][0]["left"][0]["id"]
    r7 = next(x for x in rv["unmatched_right"] if x["reference"] == "T7")["id"]
    assert c.post(f"/api/reco-sessions/{session}/manual-match", headers=admin, json={"left_ids": [leg], "right_ids": [r7]}).status_code == 409


def test_audit_trail(c, admin, session):
    ev = c.get("/api/audit", headers=admin, params={"entity_type": "reco_session", "entity_id": str(session)}).json()["events"]
    actions = {e["action"] for e in ev}
    assert {"reco.create", "reco.run", "reco.bulk_accept"} <= actions
    ex = c.get("/api/audit", headers=admin, params={"action": "reco.export"}).json()["events"]
    assert ex and ex[-1]["user"] == "admin@sreshta.local"
    accepted = c.get("/api/audit", headers=admin, params={"action": "match.accepted"}).json()["total"]
    assert accepted == 4


def test_audit_log_is_append_only_for_app_role():
    eng = create_engine(get_settings().database_url)
    with eng.connect() as conn:
        with pytest.raises(Exception, match="permission denied"):
            conn.execute(text("update audit_events set action = 'x'"))


def test_second_firm_is_isolated(c, horizon, session):
    plat = login(c, "platform@myaccountant.local")
    r = c.post("/api/admin/firms", headers=plat, json={"name": "Other CA & Co", "slug": "other", "admin_email": "boss@other.local",
                                                        "admin_name": "Boss", "admin_password": PW})
    assert r.status_code == 200, r.text
    other = login(c, "boss@other.local")
    me = c.get("/api/auth/me", headers=other).json()
    assert me["firm"]["name"] == "Other CA & Co" and me["clients"] == []
    assert c.get(f"/api/reco-sessions/{session}/review", headers=other).status_code == 404
    assert c.get(f"/api/clients/{horizon['id']}/reco-sessions", headers=other).status_code == 404
    ev = c.get("/api/audit", headers=other).json()["events"]
    assert {e["action"] for e in ev} == {"firm.create", "auth.login"}  # only its own firm's events


def test_rls_blocks_rows_even_without_app_checks():
    """Row-level security is the backstop if an API check is ever missed."""
    eng = create_engine(get_settings().database_url)
    with eng.connect() as conn:
        conn.execute(text("select set_config('app.firm_id', '999', false)"))
        assert conn.execute(text("select count(*) from records")).scalar() == 0
        assert conn.execute(text("select count(*) from clients")).scalar() == 0
        conn.execute(text("select set_config('app.firm_id', '', false)"))
        assert conn.execute(text("select count(*) from matches")).scalar() == 0
        # built-in profiles stay visible to every firm
        assert conn.execute(text("select count(*) from source_profiles")).scalar() >= 4
