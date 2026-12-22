"""Treating Rule 37 and blocked-credit lines under Checks, in bulk and remembered, and what reaches the annual ITC statement."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.audit import treat
from app.core.db import engine, session_factory, set_tenant
from app.main import app
from app.models import AuditFinding, AuditRun, GstApproval, Org, ReturnReco, User

PW = "ChangeMe-2026!"
FY = "2022-23"


def test_effective():
    assert treat.effective("blocked", 100, None, FY) == 100
    assert treat.effective("blocked", 100, {"status": "allowed"}, FY) == 0
    assert treat.effective("blocked", 100, {"status": "partly", "amount": 40}, FY) == 40
    assert treat.effective("rule37", 100, {"status": "not_applicable"}, FY) == 0
    assert treat.effective("rule37", 100, {"status": "reversed_already", "month": "2022-11"}, FY) == 100  # reversed in this year's 3B
    assert treat.effective("rule37", 100, {"status": "reversed_already", "month": "2023-05"}, FY) == 0  # in another year's
    with pytest.raises(ValueError):
        treat.check_treat("blocked", "allowed", None, "", None)
    with pytest.raises(ValueError):
        treat.check_treat("blocked", "partly", 150, "x", None, tax=100)


@pytest.fixture(scope="module")
def c():
    return TestClient(app)


def login(c, email):
    r = c.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_treat_flow(c):
    admin = login(c, "admin@sreshta.local")
    engine()
    db = session_factory()()
    set_tenant(db, None, True)
    org = db.scalar(select(Org).where(Org.name.like("Horizon%")))
    oid = org.id
    db.execute(delete(GstApproval).where(GstApproval.org_id == oid))
    db.execute(delete(AuditRun).where(AuditRun.org_id == oid))
    db.execute(delete(ReturnReco).where(ReturnReco.org_id == oid, ReturnReco.fy == FY))
    calls = dict(org.zoho_calls or {})
    calls.pop(treat.KEY, None)
    org.zoho_calls = calls
    uid = db.scalar(select(User.id).where(User.email == "admin@sreshta.local"))
    run = AuditRun(firm_id=org.firm_id, client_id=org.client_id, org_id=oid, area="gst", period_from=date(2022, 4, 1),
                   period_to=date(2023, 3, 31), as_of=date(2023, 3, 31), status="ready", created_by=uid, stats={})
    db.add(run)
    db.flush()

    def fnd(key, account, tax, party="Club Ltd"):
        return AuditFinding(firm_id=org.firm_id, client_id=org.client_id, run_id=run.id, check="blocked", key=key, level="blocked",
                            doc_kind="bill", doc_no=key, doc_date=date(2022, 6, 1), party=party, amount=tax * 100 / 18, tax=tax,
                            data={"account": account, "party": party, "gstin": "29AAACA1111A1Z1", "hsn": "", "itc": tax})

    f1, f2, f3 = fnd("bill:1:0", "Membership & Subscription", 180), fnd("bill:2:0", "Membership & Subscription", 90), fnd("bill:3:0", "Food", 36)
    db.add_all([f1, f2, f3])
    items = [{"key": f.key, "tax": float(f.tax), "account": f.data["account"], "gstin": f.data["gstin"], "party": f.data["party"], "hsn": "",
              "cgst": float(f.tax) / 2, "sgst": float(f.tax) / 2, "igst": 0} for f in (f1, f2, f3)]
    rec = ReturnReco(firm_id=org.firm_id, client_id=org.client_id, org_id=oid, fy=FY, status="ready", created_by=uid, stats={},
                     result={"tables": [], "details": [], "months": [], "annual": {
                         "source": "GSTR2B", "computed": {"8": {"cgst": 153, "sgst": 153, "igst": 0}}, "sources": {"8": "Books"},
                         "items": {"8": items, "9": []}}})
    db.add(rec)
    db.commit()
    rid, run_id, ids = rec.id, run.id, (f1.id, f2.id, f3.id)
    db.close()

    def line8():
        r = c.get(f"/api/gst-recos/{rid}", headers=admin).json()
        return next(x for x in r["result"]["annual_rows"] if x["key"] == "8")["value"]["cgst"]

    assert line8() == 153
    assert c.put(f"/api/audit-findings/{ids[2]}/treat", json={"status": "allowed"}, headers=admin).status_code == 400  # needs a reason
    x = c.put(f"/api/audit-findings/{ids[2]}/treat", json={"status": "partly", "amount": 10, "reason": "half is staff welfare"},
              headers=admin).json()
    assert x["effective"] == 10 and x["treat"]["by"]
    assert line8() == 153 - 13
    x = c.post(f"/api/audit-runs/{run_id}/treat", json={"check": "blocked", "match": "account", "value": "Membership & Subscription",
                                                         "status": "allowed", "reason": "Software subscriptions", "remember": True},
               headers=admin).json()
    assert x["lines"] == 2 and x["rule"]["value"] == "Membership & Subscription"
    assert line8() == 5
    run_out = c.get(f"/api/audit-runs/{run_id}", headers=admin).json()
    assert {f["effective"] for f in run_out["findings"] if f["check"] == "blocked"} == {0, 10}
    # the company rule treats a line with no choice of its own
    rules = c.get(f"/api/orgs/{oid}/check-rules", headers=admin).json()["rules"]
    assert len(rules) == 1
    assert treat.rule_for(rules, "blocked", treat.attrs({"account": "membership & subscription"}))
    c.put(f"/api/audit-findings/{ids[0]}/treat", json={"status": None}, headers=admin)
    one = next(f for f in c.get(f"/api/audit-runs/{run_id}", headers=admin).json()["findings"] if f["id"] == ids[0])
    assert one["treat"]["status"] == "allowed" and one["treat_rule"] and one["effective"] == 0
    assert c.delete(f"/api/orgs/{oid}/check-rules/{rules[0]['id']}", headers=admin).json()["rules"] == []
    assert line8() == 90 + 5
