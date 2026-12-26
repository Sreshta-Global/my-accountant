"""GST audit per registration: a company with one GSTIN per state keeps returns per GSTIN, splits its books by Zoho Location,
and keeps the ITC review, approvals and GSTR-9 figures per GSTIN."""

from datetime import date

from sqlalchemy import select

from app.audit import itc_review as ir
from app.audit import regs
from app.audit.recon import files_by_month
from app.core.db import session_factory, set_tenant
from app.models import Client, GstApproval, ItcLine, Org, ReturnFile, User

KA, TG, WB = "29AAIFO6014C1ZG", "36AAIFO6014C1ZH", "19AAIFO6014C1ZJ"


def _company(db):
    uid = db.scalar(select(User.id).where(User.email == "admin@sreshta.local"))
    f = db.get(User, uid).firm_id
    c = Client(firm_id=f, name="Three State LLP", gstin=KA)
    db.add(c)
    db.flush()
    o = Org(firm_id=f, client_id=c.id, name="Three State LLP (Zoho Books)",
            locations=[{"location_id": "L-HO", "name": "Head Office", "is_primary": True, "gstin": KA},
                       {"location_id": "L-TG", "name": "Hyderabad", "is_primary": False, "gstin": TG},
                       {"location_id": "L-WB", "name": "Kolkata", "is_primary": False, "gstin": None},
                       {"location_id": "L-WH", "name": "Warehouse 2", "is_primary": False, "gstin": None}],
            gst_locations={WB: "L-WB"})
    db.add(o)
    db.flush()
    return f, uid, c, o


def _r1(f, c, o, gstin, period, taxable, name, uid=None):
    return ReturnFile(uploaded_by=uid, firm_id=f, client_id=c.id, org_id=o.id, kind="GSTR1", period=period, fy="2026-27", gstin=gstin, source="json",
                      filename=name, data={"tables": {"b2b": {"taxable": taxable, "igst": 0.0, "cgst": taxable * 0.09,
                                                              "sgst": taxable * 0.09, "cess": 0.0}}, "docs": []})


def test_registrations_split_and_returns_per_gstin():
    with session_factory()() as db:
        set_tenant(db, None, True)
        f, uid, c, o = _company(db)
        got = regs.registrations(db, o)
        assert [r["gstin"] for r in got] == [KA, TG, WB] and got[0]["main"] and got[1]["location"] == "Hyderabad"
        assert regs.pick(db, o, "") == KA and regs.pick(db, o, TG.lower()) == TG and regs.key(db, o, KA) == "" and regs.key(db, o, TG) == TG
        try:
            regs.pick(db, o, "07AAIFO6014C1ZZ")
            raise AssertionError("an unknown GSTIN must be refused")
        except ValueError:
            pass

        # books: by location; no location, or a location without a GSTIN, counts under the main GSTIN
        docs = [{"id": "1", "location_id": "L-HO"}, {"id": "2", "location_id": "L-TG"}, {"id": "3", "location_id": "L-WB"},
                {"id": "4", "location_id": ""}, {"id": "5", "location_id": "L-WH"},
                {"id": "6", "location_id": "", "location_name": "hyderabad"}]  # an uploaded export with the location's name only
        books = {"invoice": docs, "bill": []}
        ka, notes = regs.split(db, o, books, KA)
        assert [d["id"] for d in ka["invoice"]] == ["1", "4", "5"] and any("no GSTIN of its own" in n for n in notes)
        assert [d["id"] for d in regs.split(db, o, books, TG)[0]["invoice"]] == ["2", "6"]
        assert [d["id"] for d in regs.split(db, o, books, WB)[0]["invoice"]] == ["3"]
        assert len(regs.split(db, o, books, regs.ALL)[0]["invoice"]) == 6

        # returns: April's GSTR-1 of two GSTINs are both kept; a file with no GSTIN counts as the main one's
        db.add_all([_r1(f, c, o, KA, "2026-04", 1000.0, "ka.json", uid), _r1(f, c, o, TG, "2026-04", 300.0, "tg.json", uid),
                    _r1(f, c, o, None, "2026-05", 50.0, "nogstin.json", uid)])
        db.flush()
        ka_files = files_by_month(db, o.id, ["2026-04", "2026-05"], KA)
        assert ka_files[("GSTR1", "2026-04")].filename == "ka.json" and ka_files[("GSTR1", "2026-05")].filename == "nogstin.json"
        tg_files = files_by_month(db, o.id, ["2026-04", "2026-05"], TG)
        assert tg_files[("GSTR1", "2026-04")].filename == "tg.json" and ("GSTR1", "2026-05") not in tg_files
        both = files_by_month(db, o.id, ["2026-04"], regs.ALL)
        assert both[("GSTR1", "2026-04")].data["tables"]["b2b"]["taxable"] == 1300.0
        db.rollback()


def test_itc_review_and_approvals_kept_per_gstin():
    with session_factory()() as db:
        set_tenant(db, None, True)
        f, uid, c, o = _company(db)
        for reg, key in (("", "29AAACA1111A1Z1|I|1"), (TG, "29AAACA1111A1Z1|I|1")):  # the same supplier invoice key under two GSTINs
            db.add(ItcLine(firm_id=f, client_id=c.id, org_id=o.id, reg=reg, fy="2026-27", key=key, group="matched", doc_type="invoice",
                           gstin="29AAACA1111A1Z1", party="S", doc_no="1", suggested="claimed", seen=True,
                           two={"taxable": 100, "igst": 18, "cgst": 0, "sgst": 0, "cess": 0}))
        db.flush()
        assert len(ir.lines_of(db, o.id, "2026-27")) == 1 and len(ir.lines_of(db, o.id, "2026-27", TG)) == 1
        ir.approve(db, f, c.id, o.id, "2026-27", uid, TG)
        assert ir.approval(db, o.id, "2026-27", reg=TG) and not ir.approval(db, o.id, "2026-27")
        assert db.scalar(select(GstApproval.reg).where(GstApproval.org_id == o.id)) == TG
        db.rollback()


def test_api_registrations_and_reco_gstin():
    from fastapi.testclient import TestClient

    from app.main import app

    with session_factory()() as db:
        set_tenant(db, None, True)
        f, uid, c, o = _company(db)
        db.add(_r1(f, c, o, TG, "2026-04", 300.0, "tg.json", uid))
        db.commit()
        oid, cid = o.id, c.id
    t = TestClient(app)
    r = t.post("/api/auth/login", json={"email": "admin@sreshta.local", "password": "ChangeMe-2026!"})
    assert r.status_code == 200, r.text
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    got = t.get(f"/api/orgs/{oid}/gst-registrations", headers=h)
    assert got.status_code == 200, got.text
    assert [x["gstin"] for x in got.json()["registrations"]] == [KA, TG, WB]
    listed = t.get(f"/api/orgs/{oid}/gst-returns", headers=h).json()
    assert listed[0]["registration"] == TG and listed[0]["replaced"] is False
    bad = t.get(f"/api/orgs/{oid}/itc-review", params={"fy": "2026-27", "gstin": "07AAIFO6014C1ZZ"}, headers=h)
    assert bad.status_code == 400
    ok = t.get(f"/api/orgs/{oid}/itc-review", params={"fy": "2026-27", "gstin": TG}, headers=h)
    assert ok.status_code == 200 and ok.json()["gstin"] == TG
    nine = t.get(f"/api/orgs/{oid}/gstr9", params={"fy": "2026-27", "gstin": TG}, headers=h).json()
    assert nine["gstin"] == TG and nine["missing"]
    with session_factory()() as db:
        set_tenant(db, None, True)
        for rf in db.scalars(select(ReturnFile).where(ReturnFile.org_id == oid)):
            db.delete(rf)
        db.delete(db.get(Org, oid))
        db.delete(db.get(Client, cid))
        db.commit()
    assert date.today()
