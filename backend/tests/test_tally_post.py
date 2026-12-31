"""Posting approved bills into Tally: the voucher, the settings, the connector round trip and the import file."""

import datetime as dt
from decimal import Decimal

from app.core.db import session_factory, set_tenant
from app.models import Bill, BillBatch, Org, TdsTax, User, Vendor
from app.tally import xmlio
from tests.test_tally import COMPANIES, GROUPS, b64, c, login  # noqa: F401  (c is the module's client fixture)

LEDGERS = """<ENVELOPE><BODY><DATA><COLLECTION>
<LEDGER NAME="HDFC Bank 1234"><GUID>p-1</GUID><PARENT>Bank Accounts</PARENT></LEDGER>
<LEDGER NAME="Stationery"><GUID>p-2</GUID><PARENT>Office Costs</PARENT></LEDGER>
<LEDGER NAME="Input CGST"><GUID>p-3</GUID><PARENT>Duties &amp; Taxes</PARENT></LEDGER>
<LEDGER NAME="Input SGST"><GUID>p-4</GUID><PARENT>Duties &amp; Taxes</PARENT></LEDGER>
<LEDGER NAME="TDS Payable 194C"><GUID>p-5</GUID><PARENT>Duties &amp; Taxes</PARENT></LEDGER>
<LEDGER NAME="Rounded Off"><GUID>p-6</GUID><PARENT>Office Costs</PARENT></LEDGER>
<LEDGER NAME="Paper &amp; Co"><GUID>p-7</GUID><PARENT>Sundry Creditors</PARENT><PARTYGSTIN>29AABCP1234Q1Z5</PARTYGSTIN></LEDGER>
</COLLECTION></DATA></BODY></ENVELOPE>"""

CREATED_ERP9 = "<RESPONSE><CREATED>1</CREATED><ALTERED>0</ALTERED><LASTVCHID>4521</LASTVCHID><ERRORS>0</ERRORS></RESPONSE>"
CREATED_PRIME = ("<ENVELOPE><HEADER><VERSION>1</VERSION><STATUS>1</STATUS></HEADER><BODY><DATA><IMPORTRESULT><CREATED>1</CREATED>"
                 "<ALTERED>0</ALTERED><DELETED>0</DELETED><LASTVCHID>88</LASTVCHID><ERRORS>0</ERRORS></IMPORTRESULT></DATA></BODY></ENVELOPE>")
NO_LEDGER = ("<RESPONSE><CREATED>0</CREATED><ALTERED>0</ALTERED><LASTVCHID>0</LASTVCHID><ERRORS>1</ERRORS>"
             "<LINEERROR>Ledger 'Stationery' does not exist!</LINEERROR></RESPONSE>")


def _next(c, h):
    return c.post("/api/tally-agent/next", headers=h).json()["job"]


def _answer(c, h, job, text=None, error=None):
    body = {"ok": True, "body_b64": b64(text)} if text is not None else {"ok": False, "error": error}
    return c.post(f"/api/tally-agent/jobs/{job['id']}", headers=h, json=body).json()


def test_post_bills_to_tally(c):  # noqa: F811
    admin = login(c, "admin@sreshta.local")
    key = c.post("/api/admin/tally/connectors", headers=admin, json={"name": "Posting PC"}).json()["key"]
    h = {"Authorization": f"Bearer {key}"}
    c.post("/api/tally-agent/hello", headers=h, json={"version": "1.1.0", "tally_ok": True})
    while (j := _next(c, h)):
        _answer(c, h, j, COMPANIES)
    cid = c.post("/api/admin/clients", headers=admin, json={"name": "Post Co", "gstin": "29AABCA9999A1Z5"}).json()["id"]
    oid = c.post(f"/api/admin/clients/{cid}/orgs", headers=admin, json={"name": "Post Co", "provider": "tally"}).json()["id"]
    c.put(f"/api/admin/orgs/{oid}/tally-company", headers=admin, json={"company": "Other & Co"})
    c.post(f"/api/orgs/{oid}/tally/sync", headers=admin)
    while (j := _next(c, h)):
        _answer(c, h, j, {"groups": GROUPS, "ledgers": LEDGERS}[j["kind"]])

    with session_factory()() as db:
        set_tenant(db, None, True)
        org = db.get(Org, oid)
        uid = db.query(User).filter(User.email == "admin@sreshta.local").one().id
        v = db.query(Vendor).filter(Vendor.org_id == oid).one()
        from app.models import LedgerAccount
        acc = db.query(LedgerAccount).filter(LedgerAccount.org_id == oid, LedgerAccount.name == "Stationery").one()
        tds = TdsTax(firm_id=org.firm_id, org_id=oid, external_id="", name="194C 1%", rate=Decimal(1))
        db.add(tds)
        b = BillBatch(firm_id=org.firm_id, client_id=cid, org_id=oid, name="Tally bills", status="ready", created_by=uid)
        db.add(b)
        db.flush()
        mk = lambda **kw: Bill(firm_id=org.firm_id, client_id=cid, org_id=oid, batch_id=b.id, status="approved",  # noqa: E731
                               bill_date=dt.date(2025, 4, 5), vendor_gstin="29AABCP1234Q1Z5", **kw)
        b1 = mk(vendor_id=v.id, bill_no="INV-9", lines=[{"taxable": "1000", "rate": "18", "account_id": acc.id}],
                adjustment=Decimal("0.40"), total=Decimal("1180.40"), tds_tax_id=None)
        b2 = mk(vendor_id=v.id, bill_no="INV-10", lines=[{"taxable": "500", "rate": "18", "account_id": acc.id}],
                total=Decimal("590"), tds_tax_id=None)
        b3 = mk(vendor_id=None, bill_no="R-1", lines=[{"taxable": "100", "rate": "0", "account_id": acc.id}], total=Decimal("100"))
        db.add_all([b1, b2, b3])
        db.flush()
        b2.tds_tax_id = tds.id
        bid, ids = b.id, [b1.id, b2.id, b3.id]
        db.commit()

    # settings: ledgers guessed by name from the chart read from Tally
    s = c.get(f"/api/orgs/{oid}/tally/settings", headers=admin).json()
    assert s["purchase_type"] == "Purchase" and s["ledgers"]["cgst"] == "Input CGST" and s["ledgers"]["round_off"] == "Rounded Off"
    assert s["ledgers"]["tds"] == "TDS Payable 194C" and s["ledgers"]["igst"] is None
    assert c.put(f"/api/orgs/{oid}/tally/settings", headers=admin, json={"ledgers": {"cgst": "Typed Ledger"}}).status_code == 422

    pv = c.get(f"/api/bill-batches/{bid}/tally-preview", headers=admin).json()
    assert pv["company"] == "Other & Co" and pv["company_open"] and pv["writes"] is None
    items = {i["bill_id"]: i for i in pv["items"]}
    one = items[ids[0]]
    assert not one["problem"], one
    assert {e["ledger"]: e["amount"] for e in one["entries"]} == {"Stationery": "1000.00", "Input CGST": "90.00", "Input SGST": "90.00",
                                                                  "Rounded Off": "0.40", "Paper & Co": "-1180.40"}
    two = {e["ledger"]: e["amount"] for e in items[ids[1]]["entries"]}
    assert two["TDS Payable 194C"] == "-5.00" and two["Paper & Co"] == "-585.00"  # TDS on the taxable value; supplier gets the rest
    assert items[ids[2]]["problem"].startswith("Pick a supplier")

    # the import file: a Purchase voucher, debits negative, the bill-wise New Ref, Tally's REMOTEID key
    r = c.get(f"/api/bill-batches/{bid}/tally-xml?ids={','.join(map(str, ids))}", headers=admin)
    assert r.status_code == 200
    x = r.text
    assert "<TALLYREQUEST>Import Data</TALLYREQUEST>" in x and "<SVCURRENTCOMPANY>Other &amp; Co</SVCURRENTCOMPANY>" in x
    assert x.count("<VOUCHER ") == 2 and f'REMOTEID="myacc-bill-' in x and 'VCHTYPE="Purchase"' in x
    assert "<LEDGERNAME>Stationery</LEDGERNAME><ISDEEMEDPOSITIVE>Yes</ISDEEMEDPOSITIVE><AMOUNT>-1000.00</AMOUNT>" in x
    assert ("<LEDGERNAME>Paper &amp; Co</LEDGERNAME><ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE><AMOUNT>1180.40</AMOUNT>"
            "<ISPARTYLEDGER>Yes</ISPARTYLEDGER><BILLALLOCATIONS.LIST><NAME>INV-9</NAME><BILLTYPE>New Ref</BILLTYPE>") in x
    xmlio.parse(x)  # well-formed

    # posting: the company typed back must match; a refusal by a read-only connector tells how to switch writing on
    assert c.post(f"/api/bill-batches/{bid}/tally-post", headers=admin, json={"bill_ids": ids, "company": "Other"}).status_code == 409
    r = c.post(f"/api/bill-batches/{bid}/tally-post", headers=admin, json={"bill_ids": [ids[0]], "company": "Other & Co"}).json()
    assert r["queued"] == 1
    j = _next(c, h)
    assert j["kind"] == "post_bill" and "IMPORTDATA" in j["xml"]
    _answer(c, h, j, error="Refused by the connector: it is set to read from Tally only.")
    it = next(i for i in c.get(f"/api/bill-batches/{bid}/tally-preview", headers=admin).json()["items"] if i["bill_id"] == ids[0])
    assert not it["posted"] and "AllowWrites" in it["last_error"]

    # Tally says a ledger is missing -> failed with Tally's words; then created -> posted once, never again
    c.post(f"/api/bill-batches/{bid}/tally-post", headers=admin, json={"bill_ids": [ids[0]], "company": "Other & Co"})
    _answer(c, h, _next(c, h), NO_LEDGER)
    it = next(i for i in c.get(f"/api/bill-batches/{bid}/tally-preview", headers=admin).json()["items"] if i["bill_id"] == ids[0])
    assert "Ledger 'Stationery' does not exist" in it["last_error"]
    c.post(f"/api/bill-batches/{bid}/tally-post", headers=admin, json={"bill_ids": [ids[0]], "company": "Other & Co"})
    assert _answer(c, h, _next(c, h), CREATED_PRIME)["status"] == "done"
    pv = c.get(f"/api/bill-batches/{bid}/tally-preview", headers=admin).json()
    it = next(i for i in pv["items"] if i["bill_id"] == ids[0])
    assert it["posted"]["where"] == "Tally" and it["posted"]["id"] == "88" and it["posted"]["status"] == "posted"
    r = c.post(f"/api/bill-batches/{bid}/tally-post", headers=admin, json={"bill_ids": [ids[0]], "company": "Other & Co"}).json()
    assert r["queued"] == 0 and r["results"][0]["result"] == "skipped"
    # and Zoho posting sees it as done too
    with session_factory()() as db:
        set_tenant(db, None, True)
        assert db.get(Bill, ids[0]).status == "posted"

    # a connector 1.2.0 reporting read only: refused before anything is queued
    c.post("/api/tally-agent/hello", headers=h, json={"version": "1.2.0", "tally_ok": True, "writes": False})
    r = c.post(f"/api/bill-batches/{bid}/tally-post", headers=admin, json={"bill_ids": [ids[1]], "company": "Other & Co"})
    assert r.status_code == 409 and "install.cmd" in r.json()["detail"]
    c.post("/api/tally-agent/hello", headers=h, json={"version": "1.2.0", "tally_ok": True, "writes": True})
    # an old copy left running beside the new one is noticed
    c.post("/api/tally-agent/hello", headers=h, json={"version": "1.2.1", "pid": 4242, "host": "PC", "tally_ok": True, "writes": True})
    c.post("/api/tally-agent/hello", headers=h, json={"version": "1.1.0", "pid": 17, "host": "PC", "tally_ok": True})
    assert c.get(f"/api/bill-batches/{bid}/tally-preview", headers=admin).json()["copies"] >= 2
    c.post("/api/tally-agent/hello", headers=h, json={"version": "1.2.0", "tally_ok": True, "writes": True})

    # the file route: after importing by hand, mark it as in Tally
    r = c.post(f"/api/bill-batches/{bid}/tally-imported", headers=admin, json={"bill_ids": [ids[1]]}).json()
    assert r["marked"] == 1
    pv = c.get(f"/api/bill-batches/{bid}/tally-preview", headers=admin).json()
    assert pv["posted"] == 2 and pv["ready"] == 0


def test_read_import_results():
    from app.tally import post as tp
    r = tp.read_result(xmlio.parse(CREATED_ERP9))
    assert r["created"] == 1 and r["voucher_id"] == "4521" and not r["lines"]
    r = tp.read_result(xmlio.parse(NO_LEDGER))
    assert r["errors"] == 1 and r["voucher_id"] is None and r["lines"] == ["Ledger 'Stationery' does not exist!"]


def test_gstr2b_bills_checked_against_tally_purchases(c):  # noqa: F811
    from app.bills import service as bs
    from app.models import BooksFile, Client
    with session_factory()() as db:
        set_tenant(db, None, True)
        any_org = db.query(Org).first()
        cl = Client(firm_id=any_org.firm_id, name="2B Tally Co")
        db.add(cl)
        db.flush()
        org = Org(firm_id=any_org.firm_id, client_id=cl.id, name="2B Tally Co", provider="tally")
        db.add(org)
        db.flush()
        uid = db.query(User).filter(User.email == "admin@sreshta.local").one().id
        b = BillBatch(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, name="2B", status="running", source="gstr2b",
                      created_by=uid, stats={})
        db.add(b)
        db.flush()
        mk = lambda no, d: Bill(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, batch_id=b.id, status="draft",  # noqa: E731
                                bill_no=no, bill_date=d, vendor_gstin="29AABCP1234Q1Z5", supplier_name="Paper and Co")
        bills = [mk("INV/0077", dt.date(2025, 4, 9)), mk("INV-78", dt.date(2025, 4, 10)), mk("X-1", dt.date(2025, 6, 1))]
        db.add_all(bills)
        bs.in_tally_check(db, b, bills, org)
        assert "No vouchers read from Tally" in b.stats["zoho_check"]
        db.add(BooksFile(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, kind="bill", filename="From Tally",
                         date_from=dt.date(2025, 4, 1), date_to=dt.date(2025, 4, 30), count=1, uploaded_by=uid,
                         data={"source": "tally", "docs": [{"number": "INV-0077", "id": "INV-0077", "gstin": "29AABCP1234Q1Z5",
                                                            "party": "Paper & Co", "date": "2025-04-09", "total": 118.0,
                                                            "voucher": "12", "voucher_type": "Purchase"}]}))
        db.flush()
        bs.in_tally_check(db, b, bills, org)
        assert [x.status for x in bills] == ["skipped", "draft", "draft"]
        assert b.stats["in_zoho"] == 1 and "1 bill fall" in b.stats["zoho_check"]
        assert "Tally" in bills[0].warnings[-1]
        db.rollback()


VOUCHER_CREATED = "<RESPONSE><CREATED>1</CREATED><ALTERED>0</ALTERED><LASTVCHID>9</LASTVCHID><ERRORS>0</ERRORS></RESPONSE>"
LEDGER_CREATED = "<RESPONSE><CREATED>1</CREATED><ALTERED>0</ALTERED><LASTVCHID>0</LASTVCHID><LASTMID>77</LASTMID><ERRORS>0</ERRORS></RESPONSE>"


def test_missing_supplier_created_in_tally(c):  # noqa: F811  (runs after test_post_bills_to_tally: Post Co, connector allows writes)
    admin = login(c, "admin@sreshta.local")
    with session_factory()() as db:
        set_tenant(db, None, True)
        org = db.query(Org).filter(Org.name == "Post Co", Org.provider == "tally").one()
        uid = db.query(User).filter(User.email == "admin@sreshta.local").one().id
        b = BillBatch(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, name="New supplier", status="ready", created_by=uid)
        db.add(b)
        db.flush()
        x = Bill(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, batch_id=b.id, status="draft", bill_no="N-1",
                 bill_date=dt.date(2025, 4, 7), vendor_gstin="27AAACN1111B1Z2", supplier_name="New Supplies LLP",
                 lines=[{"taxable": "100", "rate": "18"}], total=Decimal("118"))
        db.add(x)
        db.commit()
        bid, xid = b.id, x.id
    m = c.get(f"/api/bill-batches/{bid}/missing-vendors", headers=admin).json()
    assert m["provider"] == "tally" and m["linked"] and m["writes"] is True and m["vendors"][0]["gstin"] == "27AAACN1111B1Z2"
    r = c.post(f"/api/bill-batches/{bid}/create-vendors", headers=admin,
               json={"vendors": [{"gstin": "27AAACN1111B1Z2", "name": "New Supplies LLP", "bill_ids": [xid]}]}).json()
    assert r["queued"] == 1
    again = c.post(f"/api/bill-batches/{bid}/create-vendors", headers=admin,
                   json={"vendors": [{"gstin": "27AAACN1111B1Z2", "name": "New Supplies LLP", "bill_ids": [xid]}]}).json()
    assert again["results"][0]["result"] == "skipped"  # sent once only
    with session_factory()() as db:
        set_tenant(db, None, True)
        from app.models import TallyJob
        j = db.query(TallyJob).filter(TallyJob.kind == "create_ledger").order_by(TallyJob.id.desc()).first()
        assert "<PARENT>Sundry Creditors</PARENT>" in j.request_xml and "<PARTYGSTIN>27AAACN1111B1Z2</PARTYGSTIN>" in j.request_xml
        assert "<LEDSTATENAME>Maharashtra</LEDSTATENAME>" in j.request_xml and "<REPORTNAME>All Masters</REPORTNAME>" in j.request_xml
        xmlio.parse(j.request_xml)
    # play the connector: the next job is this one
    from app.models import TallyJob as TJ
    with session_factory()() as db:
        set_tenant(db, None, True)
        from app.tally import service as ts
        j = db.get(TJ, j.id)
        j.status = "running"
        ts.finish(db, j, True, b64(LEDGER_CREATED), None)
        db.commit()
        set_tenant(db, None, True)
        bill = db.get(Bill, xid)
        v = db.get(Vendor, bill.vendor_id)
        assert v.name == "New Supplies LLP" and v.gstin == "27AAACN1111B1Z2" and v.external_contact_id
    assert c.get(f"/api/bill-batches/{bid}/missing-vendors", headers=admin).json()["vendors"] == []


def test_missing_customer_created_in_tally(c):  # noqa: F811  (runs after the tests above: Post Co, connector allows writes)
    from app.models import Customer, SalesBatch, SalesInvoice

    admin = login(c, "admin@sreshta.local")
    with session_factory()() as db:
        set_tenant(db, None, True)
        org = db.query(Org).filter(Org.name == "Post Co", Org.provider == "tally").one()
        uid = db.query(User).filter(User.email == "admin@sreshta.local").one().id
        b = SalesBatch(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, name="New customer", status="ready", created_by=uid)
        db.add(b)
        db.flush()
        x = SalesInvoice(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, batch_id=b.id, status="draft", invoice_no="S-1",
                         customer_gstin="29AAACB2222C1Z3", customer_name="Buyer Traders", total=Decimal("118"))
        db.add(x)
        db.commit()
        bid, xid = b.id, x.id
    m = c.get(f"/api/sales-batches/{bid}/missing-customers", headers=admin).json()
    assert m["provider"] == "tally" and m["linked"] and m["writes"] is True and m["customers"][0]["gstin"] == "29AAACB2222C1Z3"
    r = c.post(f"/api/sales-batches/{bid}/create-customers", headers=admin,
               json={"customers": [{"gstin": "29AAACB2222C1Z3", "name": "Buyer Traders", "invoice_ids": [xid]}]}).json()
    assert r["queued"] == 1
    with session_factory()() as db:
        set_tenant(db, None, True)
        from app.models import TallyJob
        from app.tally import service as ts
        j = db.query(TallyJob).filter(TallyJob.kind == "create_ledger").order_by(TallyJob.id.desc()).first()
        assert "<PARENT>Sundry Debtors</PARENT>" in j.request_xml and "<LEDSTATENAME>Karnataka</LEDSTATENAME>" in j.request_xml
        j.status = "running"
        ts.finish(db, j, True, b64(LEDGER_CREATED), None)
        db.commit()
        set_tenant(db, None, True)
        inv = db.get(SalesInvoice, xid)
        cu = db.get(Customer, inv.customer_id)
        assert cu.name == "Buyer Traders" and cu.gstin == "29AAACB2222C1Z3"
    assert c.get(f"/api/sales-batches/{bid}/missing-customers", headers=admin).json()["customers"] == []


def test_sync_reads_sundry_debtors_as_customers():
    from app.models import Customer
    from app.tally import service as ts

    with session_factory()() as db:
        set_tenant(db, None, True)
        org = db.query(Org).filter(Org.name == "Post Co", Org.provider == "tally").one()
        ledgers = [{"name": "Retail Buyer", "guid": "g-cus-1", "parent": "Debtors Bangalore", "primary": None, "gstin": "29AAACR3333D1Z4",
                    "gst_type": "Regular", "state": "Karnataka", "pan": None}]
        out = ts.apply_ledgers(db, org, ledgers, {"Debtors Bangalore": "Sundry Debtors"})
        assert out["customers"] == 1 and out["customers_added"] == 1
        cu = db.query(Customer).filter(Customer.org_id == org.id, Customer.name == "Retail Buyer").one()
        assert cu.gstin == "29AAACR3333D1Z4" and cu.pan == "AAACR3333D" and cu.place == "Karnataka" and cu.external_contact_id == "g-cus-1"
        db.rollback()


def test_post_sales_to_tally(c):  # noqa: F811  (after the tests above: Post Co with a writable connector and "Buyer Traders")
    from app.models import Customer, LedgerAccount, SalesBatch, SalesInvoice, TallyJob
    from app.tally import service as ts

    admin = login(c, "admin@sreshta.local")
    with session_factory()() as db:
        set_tenant(db, None, True)
        org = db.query(Org).filter(Org.name == "Post Co", Org.provider == "tally").one()
        uid = db.query(User).filter(User.email == "admin@sreshta.local").one().id
        for n, g in (("Sales Local", "s-1"), ("Output CGST", "s-2"), ("Output SGST", "s-3")):
            db.add(LedgerAccount(firm_id=org.firm_id, org_id=org.id, name=n, external_account_id=g, is_active=True,
                                 account_type="Income" if n.startswith("Sales") else "Other Current Liability"))
        db.flush()
        acc = db.query(LedgerAccount).filter(LedgerAccount.org_id == org.id, LedgerAccount.name == "Sales Local").one()
        cu = db.query(Customer).filter(Customer.org_id == org.id, Customer.name == "Buyer Traders").one()
        b = SalesBatch(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, name="Sales to post", status="ready", created_by=uid)
        db.add(b)
        db.flush()
        kw = dict(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, batch_id=b.id, status="approved", customer_id=cu.id,
                  account_id=acc.id, invoice_date=dt.date(2025, 5, 2), lines=[{"taxable": "1000", "rate": "18"}])
        inv = SalesInvoice(invoice_no="S-100", total=Decimal("1180.20"), adjustment=Decimal("0.20"), **kw)
        cn = SalesInvoice(invoice_no="CN-1", doc_type="credit_note", ref_invoice_no="S-100", total=Decimal("1180"), **kw)
        db.add_all([inv, cn])
        db.commit()
        bid, iid, cid = b.id, inv.id, cn.id
    r = c.get(f"/api/sales-batches/{bid}/tally-preview", headers=admin).json()
    items = {i["id"]: i for i in r["items"]}
    assert items[iid]["problem"] is None and items[iid]["voucher_type"] == "Sales", items[iid]
    assert {e["ledger"]: e["amount"] for e in items[iid]["entries"]} == {
        "Sales Local": "-1000.00", "Output CGST": "-90.00", "Output SGST": "-90.00", "Rounded Off": "-0.20", "Buyer Traders": "1180.20"}
    cn_e = {e["ledger"]: e for e in items[cid]["entries"]}
    assert items[cid]["voucher_type"] == "Credit Note" and cn_e["Buyer Traders"]["amount"] == "-1180.00"
    assert cn_e["Buyer Traders"]["bill_type"] == "Agst Ref" and cn_e["Sales Local"]["amount"] == "1000.00"
    p = c.post(f"/api/sales-batches/{bid}/tally-post", headers=admin, json={"ids": [iid], "company": r["company"]}).json()
    assert p["queued"] == 1
    with session_factory()() as db:
        set_tenant(db, None, True)
        j = db.query(TallyJob).filter(TallyJob.kind == "post_sale").order_by(TallyJob.id.desc()).first()
        assert 'REMOTEID="myacc-sale-' in j.request_xml and "<VOUCHERNUMBER>S-100</VOUCHERNUMBER>" in j.request_xml
        xmlio.parse(j.request_xml)
        j.status = "running"
        ts.finish(db, j, True, b64(VOUCHER_CREATED), None)
        db.commit()
        set_tenant(db, None, True)
        assert db.get(SalesInvoice, iid).status == "posted"
    r = c.get(f"/api/sales-batches/{bid}/tally-preview", headers=admin).json()
    assert {i["id"]: i for i in r["items"]}[iid]["posted"]["where"] == "Tally"
    # an invoice made from a proposal: the voucher says for what
    from app.tally import sales_post as sp
    with session_factory()() as db:
        set_tenant(db, None, True)
        pr = SalesInvoice(invoice_no="S-101", total=Decimal("1180"), source="proposal", order_id="SAMPLE/1", **{**kw, "lines": [{"taxable": "1000", "rate": "18", "key": "svc:x", "description": "GST Registration", "hsn": "998231"}]})
        db.add(pr)
        db.flush()
        pl = sp.plan(db, db.get(Org, pr.org_id), [pr])[0]
        assert not pl.problem and "Proposal SAMPLE/1 · GST Registration" in sp.voucher_xml(pr, pl, "Buyer Traders")
        db.rollback()


def test_marketplace_check_against_tally():
    from app.models import BooksFile, EcoSettings, SalesBatch, SalesInvoice, TallyJob
    from app.sales.eco_service import tally_check

    with session_factory()() as db:
        set_tenant(db, None, True)
        org = db.query(Org).filter(Org.name == "Post Co", Org.provider == "tally").one()
        uid = db.query(User).filter(User.email == "admin@sreshta.local").one().id
        db.add(BooksFile(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, kind="invoice", filename="Tally", count=2,
                         date_from=dt.date(2025, 4, 1), date_to=dt.date(2025, 4, 30), uploaded_by=uid,
                         data={"source": "tally", "docs": [
                             {"kind": "invoice", "number": "IN-1", "date": "2025-04-05", "total": 118, "party": "Amazon B2C", "gstin": ""},
                             {"kind": "invoice", "number": "IN-2", "date": "2025-04-01", "total": 500, "party": "Someone Else", "gstin": ""}]}))
        es = db.query(EcoSettings).filter(EcoSettings.org_id == org.id).one_or_none()
        if es is None:
            es = EcoSettings(firm_id=org.firm_id, org_id=org.id, config={})
            db.add(es)
        es.config = {**(es.config or {}), "numbering": {"Amazon": {"prefix": "AMZ-", "suffix": "", "when": "clash"}}}
        b = SalesBatch(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, name="Amazon Apr", status="ready", created_by=uid, source="eco")
        db.add(b)
        db.flush()
        kw = dict(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, batch_id=b.id, status="draft", source="eco",
                  customer_name="Amazon B2C", lines=[{"taxable": "100", "rate": "18"}])
        same = SalesInvoice(invoice_no="IN-1", invoice_date=dt.date(2025, 4, 5), total=Decimal("118"), **kw)
        clash = SalesInvoice(invoice_no="IN-2", invoice_date=dt.date(2025, 4, 9), total=Decimal("118"), **kw)
        may = SalesInvoice(invoice_no="IN-3", invoice_date=dt.date(2025, 5, 2), total=Decimal("118"), **kw)
        db.add_all([same, clash, may])
        db.flush()
        before = db.query(TallyJob).filter(TallyJob.kind == "vouchers").count()
        tally_check(db, b, [same, clash, may], "Amazon", org)
        assert same.status == "skipped" and same.extracted["in_zoho"]["where"] == "Tally"
        assert clash.invoice_no == "AMZ-IN-2" and clash.extracted["report_no"] == "IN-2"
        assert b.stats["in_zoho"] == 1 and b.stats["renumbered"] == 1 and "not read from Tally yet" in b.stats["zoho_check"]
        assert db.query(TallyJob).filter(TallyJob.kind == "vouchers").count() > before  # May asked of the connector
        db.rollback()


def test_settlement_into_tally():
    from app.models import (Customer, DepositAccount, EcoPayout, EcoSettings, EcoSettlement, LedgerAccount, SalesBatch,
                            SalesInvoice, ZohoPost)
    from app.tally import eco_post as ep

    with session_factory()() as db:
        set_tenant(db, None, True)
        org = db.query(Org).filter(Org.name == "Post Co", Org.provider == "tally").one()
        uid = db.query(User).filter(User.email == "admin@sreshta.local").one().id
        f = dict(firm_id=org.firm_id, org_id=org.id)
        settle = DepositAccount(name="Amazon Settlement", external_account_id="t-set", account_type="Bank", is_active=True, **f)
        hdfc = DepositAccount(name="HDFC Bank", external_account_id="t-hdfc", account_type="Bank", is_active=True, **f)
        tcs = LedgerAccount(name="TCS Receivable", external_account_id="t-tcs", is_active=True, **f)
        b2c = Customer(name="Amazon B2C", external_contact_id="t-amz", is_active=True, **f)
        db.add_all([settle, hdfc, tcs, b2c])
        db.flush()
        es = db.query(EcoSettings).filter(EcoSettings.org_id == org.id).one_or_none() or EcoSettings(config={}, **f)
        db.add(es)
        es.config = {**(es.config or {}), "tcs_account_id": tcs.id, "rates": {"Amazon": {"tcs": 0.5, "tds": 0}},
                     "settlement": {"Amazon": {"transfers": True, "payout_bank_id": hdfc.id, "tds_tcs": True}}}
        b = SalesBatch(client_id=org.client_id, firm_id=org.firm_id, org_id=org.id, name="Amz sales", status="ready", created_by=uid, source="eco")
        db.add(b)
        db.flush()
        inv = SalesInvoice(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, batch_id=b.id, status="posted", source="eco",
                           marketplace="Amazon", order_id="O-1", invoice_no="AMZ-1", invoice_date=dt.date(2025, 4, 3), customer_id=b2c.id,
                           total=Decimal("118"), lines=[{"taxable": "100", "rate": "18"}], extracted={"taxable": "100", "order_ids": ["O-1"]})
        db.add(inv)
        db.flush()
        db.add(ZohoPost(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, entity_type="sales_invoice", entity_id=inv.id,
                        action="tally", status="posted", posted_by=uid))
        s = EcoSettlement(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, marketplace="Amazon", name="Apr payouts",
                          bank_account_id=settle.id, created_by=uid)
        db.add(s)
        db.flush()
        p = EcoPayout(firm_id=org.firm_id, org_id=org.id, settlement_id=s.id, ref="SET-9", date=dt.date(2025, 4, 10), bank=Decimal("90"),
                      sales=Decimal("168"), refunds=Decimal("0"), status="approved", orders=[{"order_id": "O-1", "sold": "118", "refunded": "0"}])
        db.add(p)
        db.flush()
        items = {i.id: i for i in ep.plan(db, s, [p], today=dt.date(2025, 6, 1))}
        r = items[f"payout:{p.id}:receipt"]
        assert r.problem is None, r.problem
        assert r.entries[0] == {"ledger": "Amazon Settlement", "amount": Decimal("168.00")}
        bills = r.entries[1]["bills"]
        assert {(x["name"], x["type"], x["amount"]) for x in bills} == {("AMZ-1", "Agst Ref", Decimal("118.00")),
                                                                         ("Amazon payout SET-9", "On Account", Decimal("50.00"))}
        t = items[f"payout:{p.id}:transfer"]
        assert t.entries == [{"ledger": "HDFC Bank", "amount": Decimal("90.00")}, {"ledger": "Amazon Settlement", "amount": Decimal("-90.00")}]
        tc = next(i for i in items.values() if i.kind == "tcs")
        assert tc.amount == Decimal("0.50") and tc.entries[0]["ledger"] == "TCS Receivable" and tc.vtype == "Journal"
        x = ep.voucher_xml(org.firm_id, r)
        xmlio.parse("<ENVELOPE>" + x + "</ENVELOPE>")
        assert "<BILLTYPE>Agst Ref</BILLTYPE><AMOUNT>118.00</AMOUNT>" in x and 'VCHTYPE="Receipt"' in x
        db.rollback()
