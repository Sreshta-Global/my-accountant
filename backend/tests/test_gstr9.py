"""GSTR-9 and GSTR-9C from the year's returns, the returns-vs-books run and the approved ITC review."""

import io

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.audit import gstr9
from app.core.db import engine, session_factory, set_tenant
from app.main import app
from app.models import GstAnnual, GstApproval, ItcLine, Org, ReturnFile, ReturnReco, User

PW = "ChangeMe-2026!"
FY = "2023-24"


def h(taxable=0.0, igst=0.0, cgst=0.0, sgst=0.0, cess=0.0):
    return {"taxable": taxable, "igst": igst, "cgst": cgst, "sgst": sgst, "cess": cess}


def doc(section, no, taxable, igst=0.0, cgst=0.0, sgst=0.0):
    return {"section": section, "gstin": None, "party": None, "no": no, "date": "2023-06-01", **h(taxable, igst, cgst, sgst)}


@pytest.fixture(scope="module")
def c():
    return TestClient(app)


def login(c, email):
    r = c.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_gstr9_flow(c):
    admin = login(c, "admin@sreshta.local")
    engine()
    db = session_factory()()
    set_tenant(db, None, True)
    org = db.scalar(select(Org).where(Org.name.like("Horizon%")))
    oid = org.id
    for m in (GstApproval, ItcLine, GstAnnual):
        db.execute(delete(m).where(m.org_id == oid))
    uid = db.scalar(select(User.id).where(User.email == "admin@sreshta.local"))
    base = dict(firm_id=org.firm_id, client_id=org.client_id, org_id=oid, fy=FY, source="json", uploaded_by=uid)
    r1 = {"b2b": h(1000, cgst=90, sgst=90), "b2cs": h(500, cgst=45, sgst=45), "b2b_rcm": h(200), "exempt": h(50), "nil": h(30),
          "exp": h(400, igst=36)}
    db.add(ReturnFile(kind="GSTR1", period="2023-06", filename="r1.json", **base, data={"tables": r1, "docs": [
        doc("exp", "E1", 300, igst=36), doc("exp", "E2", 100), doc("credit note", "C1", 100, cgst=9, sgst=9)],
        "hsn": [{"hsn": "998314", "desc": "IT", "uqc": "NA", "qty": 0, "rate": 18, "taxable": 1500, "igst": 0, "cgst": 135, "sgst": 135, "cess": 0}]}))
    db.add(ReturnFile(kind="GSTR3B", period="2023-06", filename="3b.json", **base, data={"tables": {
        "3.1d": h(100, cgst=9, sgst=9), "4A3": h(0, cgst=9, sgst=9), "4A5": h(0, cgst=60, sgst=60), "4B2": h(0, cgst=5, sgst=5),
        "4D2": h(0, igst=7), "6.1_cash": h(0, cgst=40, sgst=40), "6.1_itc": h(0, igst=12, cgst=20, sgst=20),
        "6.1_fee": h(0, cgst=25, sgst=25)}}))
    db.add(ReturnFile(kind="GSTR2B", period="2023-06", filename="2b.json", **base, data={"tables": {"impg": h(1000, igst=180)}, "docs": []}))
    annual = {"source": "GSTR2B", "computed": {"1": {"cgst": 70, "sgst": 70, "igst": 0}, "7": {"cgst": 2, "sgst": 2, "igst": 0},
                                                  "8": {"cgst": 1, "sgst": 1, "igst": 0}}, "sources": {}}
    itc_books = {"code": "itc_books", "measures": [{"key": k} for k in ("igst", "cgst", "sgst", "cess")],
                 "total": [[0, 0, 0], [65, 66, -1], [65, 66, -1], [0, 0, 0]]}
    rec = ReturnReco(firm_id=org.firm_id, client_id=org.client_id, org_id=oid, fy=FY, status="ready", created_by=uid,
                     result={"tables": [itc_books], "details": [], "annual": annual, "gstr9_books": {"6C": h(0, cgst=2, sgst=2)},
                             "hsn_books": {"outward": [], "inward": [{"hsn": "8471", "desc": "Laptop", "uqc": "NOS", "qty": 2, "rate": 18,
                                                                       "taxable": 100, "igst": 18, "cgst": 0, "sgst": 0, "cess": 0}]}})
    db.add(rec)
    db.add(ItcLine(firm_id=org.firm_id, client_id=org.client_id, org_id=oid, fy=FY, key="X|I|1", group="matched", doc_type="invoice",
                   two={"cgst": 4, "sgst": 4}, books={"cgst": 4, "sgst": 4}, status="claimed_next"))
    db.commit()
    rid = rec.id
    db.close()

    r = c.get(f"/api/orgs/{oid}/gstr9", params={"fy": FY}, headers=admin).json()
    assert r["missing"] == ["GSTR-1 vs books is not approved yet", "The ITC review is not approved yet"] and "gstr9" not in r
    assert c.post(f"/api/orgs/{oid}/gstr1-approval", json={"fy": FY}, headers=admin).status_code == 200
    assert c.post(f"/api/orgs/{oid}/itc-review/approve", json={"fy": FY}, headers=admin).status_code == 200
    r = c.get(f"/api/orgs/{oid}/gstr9", params={"fy": FY}, headers=admin).json()
    assert r["missing"] == []
    g = {x["code"]: x["value"] for x in r["gstr9"] if x["kind"] != "head"}
    assert g["4A"]["taxable"] == 500 and g["4B"]["taxable"] == 1000 and g["4C"] == h(300, igst=36) and g["4G"]["cgst"] == 9
    assert g["4I"]["taxable"] == 100 and g["4N"]["taxable"] == 500 + 1000 + 300 + 100 - 100
    assert g["5A"]["taxable"] == 100 and g["5C"]["taxable"] == 200 and g["5D"]["taxable"] == 50 and g["5E"]["taxable"] == 30
    assert g["5N"]["taxable"] == 1800 + 380 - 100
    assert g["6A"]["cgst"] == 69 and g["6B"]["cgst"] == 60 and g["6D"]["cgst"] == 9 - 2 and g["6J"]["cgst"] == 0
    assert g["7E"]["cgst"] == 1 and g["7H"]["cgst"] == 4 and g["7I"]["cgst"] == 5 and g["7J"]["cgst"] == 64
    assert g["8A"]["cgst"] == 68 and g["8C"]["cgst"] == 4 and g["8D"]["cgst"] == 68 - 60 - 4 and g["8F"]["igst"] == 7
    assert g["13"]["cgst"] == 4
    assert g["6C"]["cgst"] == 2 and g["6D"]["cgst"] == 7 and g["8G"]["igst"] == 180
    assert g["9C"]["cgst"] == 40 and g["9I"]["igst"] == 12 and g["19"]["sgst"] == 25
    assert r["hsn"]["17"]["rows"][0]["hsn"] == "998314" and r["hsn"]["17"]["rows"][0]["cgst"] == 135
    assert "GSTR-1 Table 12" in r["hsn"]["17"]["source"] and r["hsn"]["18"]["rows"][0]["igst"] == 18
    nc = {x["code"]: x["value"] for x in r["gstr9c"] if x["kind"] != "head"}
    assert nc["5Q"]["taxable"] == 2080 and nc["7F"]["taxable"] == 1700 and nc["12A"]["cgst"] == 66 and nc["12C"]["cgst"] == 4
    assert nc["12E"]["cgst"] == 64 and nc["12F"]["cgst"] == 64 - 62

    # typed-in figures need a reason; totals can't be typed
    x = c.put(f"/api/orgs/{oid}/gstr9", json={"fy": FY, "form": "gstr9c", "lines": {"5A": {"taxable": 2100, "note": ""}}}, headers=admin)
    assert x.status_code == 400
    assert c.put(f"/api/orgs/{oid}/gstr9", json={"fy": FY, "form": "gstr9c", "lines": {"5P": {"taxable": 1, "note": "x"}}},
                 headers=admin).status_code == 400
    x = c.put(f"/api/orgs/{oid}/gstr9", json={"fy": FY, "form": "gstr9c", "lines": {"5A": {"taxable": 2100, "note": "Audited P&L"},
                                                                                    "5O": {"taxable": -20, "note": "Rounding"}}}, headers=admin)
    nc = {x["code"]: x for x in x.json()["gstr9c"] if x["kind"] != "head"}
    assert nc["5P"]["value"]["taxable"] == 2080 and nc["5R"]["value"]["taxable"] == 0 and nc["5A"]["changed"]

    x = c.get(f"/api/orgs/{oid}/gstr9/excel", params={"fy": FY}, headers=admin)
    wb = openpyxl.load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames[:2] == ["GSTR-9", "GSTR-9C"]
    # the whole working: a draft Excel, then finalise and lock
    x = c.get(f"/api/orgs/{oid}/annual-working/excel", params={"fy": FY}, headers=admin)
    assert x.status_code == 200 and "DRAFT" in x.headers["content-disposition"]
    wb = openpyxl.load_workbook(io.BytesIO(x.content))
    assert wb["Cover"]["A2"].value == "DRAFT"
    assert {"Annual ITC statement", "GSTR-9", "GSTR-9C", "ITC review lines"} <= set(wb.sheetnames)
    cover = [r[0] for r in wb["Cover"].iter_rows(values_only=True)]
    assert "GSTR-9C" in cover  # hand changes listed
    x = c.post(f"/api/orgs/{oid}/annual-working/lock", json={"fy": FY}, headers=admin)
    assert x.status_code == 200 and x.json()["locked"]["reco_id"] == rid
    assert c.post(f"/api/orgs/{oid}/annual-working/lock", json={"fy": FY}, headers=admin).status_code == 409
    assert c.put(f"/api/orgs/{oid}/gstr9", json={"fy": FY, "form": "gstr9c", "lines": {"5A": None}}, headers=admin).status_code == 409
    assert c.put(f"/api/gst-recos/{rid}/annual", json={"lines": {"10": None}}, headers=admin).status_code == 409
    assert c.delete(f"/api/orgs/{oid}/gstr1-approval", params={"fy": FY}, headers=admin).status_code == 409
    assert c.delete(f"/api/orgs/{oid}/itc-review/approve", params={"fy": FY}, headers=admin).status_code == 409
    # a later upload doesn't move the locked figures
    db = session_factory()()
    set_tenant(db, None, True)
    db.add(ReturnFile(kind="GSTR3B", period="2023-07", filename="3b7.json", **base, data={"tables": {"4A5": h(0, cgst=10, sgst=10)}}))
    db.commit()
    db.close()
    g6 = lambda r: next(x for x in r["gstr9"] if x["code"] == "6B")["value"]["cgst"]  # noqa: E731
    assert g6(c.get(f"/api/orgs/{oid}/gstr9", params={"fy": FY}, headers=admin).json()) == 60
    wb = openpyxl.load_workbook(io.BytesIO(c.get(f"/api/orgs/{oid}/annual-working/excel", params={"fy": FY}, headers=admin).content))
    assert wb["Cover"]["A2"].value == "FINAL"
    staff = login(c, "staff@sreshta.local")
    assert c.post(f"/api/orgs/{oid}/annual-working/unlock", json={"fy": FY, "reason": "x"}, headers=staff).status_code in (403, 404)
    assert c.post(f"/api/orgs/{oid}/annual-working/unlock", json={"fy": FY, "reason": " "}, headers=admin).status_code == 400
    r = c.post(f"/api/orgs/{oid}/annual-working/unlock", json={"fy": FY, "reason": "Supplier amendment"}, headers=admin).json()
    assert "locked" not in r and g6(r) == 70

    # unlocking GSTR-1 takes GSTR-9 away again
    assert c.delete(f"/api/orgs/{oid}/gstr1-approval", params={"fy": FY}, headers=admin).json()["missing"] == ["GSTR-1 vs books is not approved yet"]


def test_forms_have_unique_codes():
    for spec in (gstr9.GSTR9, gstr9.GSTR9C):
        codes = [c for c, _, op in spec if op != "head"]
        assert len(codes) == len(set(codes))
