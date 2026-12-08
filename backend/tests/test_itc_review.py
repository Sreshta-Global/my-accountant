"""ITC review: matching 2A/2B to the books, suggested statuses, approval and the next year's brought-forward lines."""

import io
from datetime import date
from types import SimpleNamespace as NS

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.audit import itc_review as ir
from app.core.db import engine, session_factory, set_tenant
from app.main import app
from app.models import GstApproval, ItcLine, Org

PW = "ChangeMe-2026!"
START, END = date(2025, 4, 1), date(2026, 3, 31)


def two(gstin, no, d, tax, section="b2b", **kw):
    return {"section": section, "gstin": gstin, "party": "Supplier " + gstin[-3:], "no": no, "date": d, "taxable": tax * 100 / 18,
            "igst": tax, "cgst": 0.0, "sgst": 0.0, "cess": 0.0, "rcm": False, "itc": True, **kw}


def files_of(by_period):
    f = {p: NS(kind="GSTR2B", data={"docs": docs}) for p, docs in by_period.items()}
    return f, (lambda files, p: (files.get(p), "GSTR2B") if files.get(p) else (None, None))


def book(gstin, no, d, tax, kind="bill", i=None):
    return {"key": f"{gstin}|{'C' if kind == 'vendorcredit' else 'I'}|{ir.norm_no(no)}", "gstin": gstin, "party": "Books " + gstin[-3:],
            "no": no, "norm": ir.norm_no(no), "date": d, "doc_type": "credit note" if kind == "vendorcredit" else "invoice", "kind": kind,
            "id": i or no, "taxable": tax * 100 / 18, "igst": tax, "cgst": 0.0, "sgst": 0.0, "cess": 0.0}


G1, G2, G3 = "29AAACA1111A1Z1", "29AAACB2222B1Z2", "27AAACC3333C1Z3"


def test_match_and_groups():
    months = [f"2025-{m:02d}" for m in range(4, 13)] + [f"2026-{m:02d}" for m in range(1, 4)]
    nxt = [f"2026-{m:02d}" for m in range(4, 12)]
    files, inward = files_of({
        "2025-05": [two(G1, "INV/001/25-26", "2025-05-02", 180), two(G1, "INV-2", "2025-05-03", 90), two(G2, "77", "2025-05-04", 36),
                    two(G2, "R1", "2025-05-05", 50, rcm=True), two(G2, "CN1", "2025-05-09", 18, section="credit note")],
        "2026-05": [two(G3, "L9", "2026-03-20", 72), two(G3, "NX", "2026-04-20", 10)],
    })
    t = ir.two_docs(files, months, nxt, START, END, inward)
    assert sorted(x["no"] for x in t) == ["77", "CN1", "INV-2", "INV/001/25-26", "L9"]  # no RCM, nothing dated next year
    assert [x["late"] for x in t if x["no"] == "L9"] == [True]
    b = [book(G1, "INV00125-26", "2025-05-02", 180),  # same number written differently
         book(G1, "2", "2025-05-03", 90.4),  # ends with the 2B number? too short, but same date and ITC within a rupee
         book(G2, "77", "2025-05-04", 30),  # ITC differs
         book(G3, "L9", "2026-03-20", 72),  # reported next year
         book(G2, "OWN-5", "2025-06-01", 18)]  # not in 2B
    rows = {r["key"]: r for r in ir.match(t, b)}
    got = {k: (bool(r["two"]), bool(r["books"])) for k, r in rows.items()}
    n = ir.norm_no
    assert got == {f"{G1}|I|{n('INV/001/25-26')}": (True, True), f"{G1}|I|{n('INV-2')}": (True, True), f"{G2}|I|77": (True, True),
                   f"{G2}|C|CN1": (True, False), f"{G3}|I|L9": (True, True), f"{G2}|I|OWN5": (False, True)}


def test_suggestions():
    assert ir._suggest("matched", {"late": False}, {}, "2025-26", date(2026, 6, 1))[0] == "claimed"
    assert ir._suggest("matched", {"late": True, "period": "2026-05"}, {}, "2025-26", date(2026, 6, 1))[0] == "claimed_next"
    assert ir._suggest("two_only", {"doc_type": "invoice"}, None, "2025-26", date(2026, 6, 1))[0] == "carried_forward"
    assert ir._suggest("two_only", {"doc_type": "invoice"}, None, "2025-26", date(2026, 12, 1))[0] == "lapsed"
    assert ir._suggest("two_only", {"doc_type": "credit note"}, None, "2025-26", date(2026, 6, 1))[0] == "reversed"
    assert ir._suggest("books_only", None, {}, "2025-26", date(2026, 6, 1))[0] is None
    assert ir.deadline("2025-26") == date(2026, 11, 30)


# ---- with the database and the API --------------------------------------------------------------------------
@pytest.fixture(scope="module")
def c():
    return TestClient(app)


def login(c, email):
    r = c.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _rows(t, b):
    return ir.match(t, b)


def test_review_approve_and_bring_forward(c):
    admin, staff = login(c, "admin@sreshta.local"), login(c, "staff@sreshta.local")
    me = c.get("/api/auth/me", headers=admin).json()
    (cl,) = [x for x in me["clients"] if x["name"] == "Horizon Tech Trading LLP"]
    oid = cl["orgs"][0]["id"]
    engine()
    db = session_factory()()
    set_tenant(db, None, True)
    org = db.get(Org, oid)
    db.execute(delete(GstApproval).where(GstApproval.org_id == oid))
    db.execute(delete(ItcLine).where(ItcLine.org_id == oid))
    rec = NS(firm_id=org.firm_id, client_id=org.client_id, org_id=oid, fy="2025-26")

    def t_(g, no, d, tax, late=False, section="b2b"):
        x = two(g, no, d, tax, section=section)
        typ = "credit note" if section == "credit note" else "invoice"
        return {"key": f"{g}|{'C' if typ == 'credit note' else 'I'}|{ir.norm_no(no)}", "gstin": g, "party": x["party"], "no": no,
                "norm": ir.norm_no(no), "date": d, "doc_type": typ, "kind": "GSTR2B", "period": d[:7], "late": late,
                "taxable": x["taxable"], "igst": tax, "cgst": 0.0, "sgst": 0.0, "cess": 0.0}

    two_ = [t_(G1, "A1", "2025-05-02", 180), t_(G1, "A2", "2025-06-02", 90), t_(G2, "B1", "2026-02-02", 36),
            t_(G3, "C1", "2026-03-20", 72, late=True)]
    books_ = [book(G1, "A1", "2025-05-02", 180), book(G3, "C1", "2026-03-20", 72), book(G2, "OWN", "2025-07-01", 18)]
    res = ir.refresh(db, rec, _rows(two_, books_), today=date(2026, 6, 1))
    db.commit()
    set_tenant(db, None, True)
    assert res["lines"] == 5
    r = c.get(f"/api/orgs/{oid}/itc-review", params={"fy": "2025-26"}, headers=admin).json()
    by = {ln["no"]: ln for ln in r["lines"]}
    assert {k: (v["group"], v["suggested"]) for k, v in by.items()} == {
        "A1": ("matched", "claimed"), "A2": ("two_only", "carried_forward"), "B1": ("two_only", "carried_forward"),
        "C1": ("matched", "claimed_next"), "OWN": ("books_only", None)}

    # approving needs a status on every line
    x = c.post(f"/api/orgs/{oid}/itc-review/approve", json={"fy": "2025-26"}, headers=admin)
    assert x.status_code == 400 and "1 line still needs a status" in x.json()["detail"]
    x = c.put(f"/api/orgs/{oid}/itc-review/lines", json={"fy": "2025-26", "ids": [by["OWN"]["id"]], "status": "reversed",
                                                         "note": "Supplier never filed"}, headers=admin)
    assert x.status_code == 200
    x = c.put(f"/api/orgs/{oid}/itc-review/lines", json={"fy": "2025-26", "ids": [by["B1"]["id"]], "status": "lapsed"}, headers=admin)
    assert x.status_code == 200
    assert c.post(f"/api/orgs/{oid}/itc-review/approve", json={"fy": "2025-26"}, headers=staff).status_code == 403  # no audit rights
    x = c.post(f"/api/orgs/{oid}/itc-review/approve", json={"fy": "2025-26"}, headers=admin)
    assert x.status_code == 200, x.text
    tot = x.json()["approval"]["totals"]
    assert tot["claimed"]["igst"] == 180 and tot["carried_forward"]["igst"] == 90 and tot["claimed_next"]["igst"] == 72
    # locked: no changes, and a re-run leaves it alone
    assert c.put(f"/api/orgs/{oid}/itc-review/lines", json={"fy": "2025-26", "ids": [by["A2"]["id"]], "status": "claimed"},
                 headers=admin).status_code == 409
    db.expire_all()
    set_tenant(db, None, True)
    assert ir.refresh(db, rec, [], today=date(2026, 6, 1)) == {"locked": True}

    # next year: A2 (carried forward) and C1 (claimed next FY) come in as brought forward
    nrec = NS(**{**rec.__dict__, "fy": "2026-27"})
    db.expire_all()
    set_tenant(db, None, True)
    res = ir.refresh(db, nrec, _rows([t_(G3, "C1", "2026-03-20", 72)], [book(G1, "A2", "2026-08-01", 90)]), today=date(2026, 9, 1))
    db.commit()
    set_tenant(db, None, True)
    r = c.get(f"/api/orgs/{oid}/itc-review", params={"fy": "2026-27"}, headers=admin).json()
    got = {ln["no"]: (ln["group"], ln["suggested"], ln["origin_fy"]) for ln in r["lines"]}
    assert got == {"A2": ("bf", "claimed", "2025-26"), "C1": ("bf", "claimed", "2025-26")}
    assert r["py"] == {"fy": "2025-26", "lines": 5, "approved": True}

    # a carried-forward line past the Section 16(4) time limit is suggested Lapsed
    res = ir.refresh(db, nrec, [], today=date(2026, 12, 5))
    db.commit()
    set_tenant(db, None, True)
    r = c.get(f"/api/orgs/{oid}/itc-review", params={"fy": "2026-27"}, headers=admin).json()
    assert {ln["no"]: ln["suggested"] for ln in r["lines"]} == {"A2": "lapsed", "C1": "claimed"}

    # Excel, and only a firm admin unlocks
    x = c.get(f"/api/orgs/{oid}/itc-review/excel", params={"fy": "2025-26"}, headers=admin)
    wb = openpyxl.load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Summary", "Lines"] and wb["Lines"].max_row == 6
    assert c.delete(f"/api/orgs/{oid}/itc-review/approve", params={"fy": "2025-26"}, headers=staff).status_code == 403
    assert c.delete(f"/api/orgs/{oid}/itc-review/approve", params={"fy": "2025-26"}, headers=admin).json()["approval"] is None
    db.close()


def test_annual_patch():
    a = {"computed": {"2": {"cgst": 1, "sgst": 1, "igst": 1}}, "sources": {"2": "x"}}
    p = ir.with_patch(a, {"2": ({"cgst": 0, "sgst": 0, "igst": 5}, "review")})
    assert p["computed"]["2"]["igst"] == 5 and p["sources"]["2"] == "review" and a["computed"]["2"]["igst"] == 1
    assert ir.with_patch(a, None) is a


def test_reconcile_run_fills_the_review(c):
    """The returns-vs-books run refreshes the review: a GSTR-2B with no books gives lines in 2A/2B only."""
    from app.audit import recon
    from app.models import ReturnFile, ReturnReco, User

    engine()
    db = session_factory()()
    set_tenant(db, None, True)
    org = db.scalar(select(Org).where(Org.name.like("Horizon%")))
    db.execute(delete(GstApproval).where(GstApproval.org_id == org.id))
    db.execute(delete(ItcLine).where(ItcLine.org_id == org.id))
    uid = db.scalar(select(User.id).where(User.email == "admin@sreshta.local"))
    f = ReturnFile(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, kind="GSTR2B", period="2024-06", fy="2024-25", source="json",
                   filename="2b.json", data={"tables": {}, "docs": [two(G1, "Z-1", "2024-06-03", 180)]}, uploaded_by=uid)
    rec = ReturnReco(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, fy="2024-25", status="running", created_by=uid,
                     stats={"source": "upload"})
    db.add_all([f, rec])
    db.flush()
    recon.run(db, rec, lambda *a: None)
    assert rec.stats["itc_review"]["lines"] == 1
    (ln,) = db.scalars(select(ItcLine).where(ItcLine.org_id == org.id, ItcLine.fy == "2024-25"))
    assert (ln.group, ln.suggested) == ("two_only", "lapsed")  # FY 2024-25's time limit was 30-Nov-2025
    db.rollback()
    db.close()
