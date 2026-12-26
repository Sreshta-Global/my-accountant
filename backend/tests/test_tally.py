"""Tally connector: key, heartbeat, company list, mapping, Sync from Tally into the chart of accounts."""

import base64

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.tally import xmlio

PW = "ChangeMe-2026!"

COMPANIES = """<ENVELOPE><BODY><DATA><COLLECTION>
<COMPANY NAME="Acme Traders 2025-26"><GUID>abc-1</GUID><BOOKSFROM>20250401</BOOKSFROM><STARTINGFROM>20250401</STARTINGFROM></COMPANY>
<COMPANY NAME="Other &amp; Co"><GUID>abc-2</GUID></COMPANY>
</COLLECTION></DATA></BODY></ENVELOPE>"""

GROUPS = """<ENVELOPE><BODY><DATA><COLLECTION>
<GROUP NAME="Bank Accounts"><PARENT>&#4; Primary</PARENT></GROUP>
<GROUP NAME="Sundry Creditors"><PARENT>&#4; Primary</PARENT></GROUP>
<GROUP NAME="Indirect Expenses"><PARENT>&#4; Primary</PARENT></GROUP>
<GROUP NAME="Office Costs"><PARENT>Indirect Expenses</PARENT></GROUP>
<GROUP NAME="Duties &amp; Taxes"><PARENT>&#4; Primary</PARENT></GROUP>
</COLLECTION></DATA></BODY></ENVELOPE>"""

# PRIMARY left empty on purpose for two ledgers: older releases may not answer $_PrimaryGroup, so groups fill it
LEDGERS = """<ENVELOPE><BODY><DATA><COLLECTION>
<LEDGER NAME="HDFC Bank 1234"><GUID>g-1</GUID><PARENT>Bank Accounts</PARENT><MAPRIMARY>Bank Accounts</MAPRIMARY><CLOSINGBALANCE>-1500.00</CLOSINGBALANCE></LEDGER>
<LEDGER NAME="Stationery"><GUID>g-2</GUID><PARENT>Office Costs</PARENT></LEDGER>
<LEDGER NAME="Input CGST"><GUID>g-3</GUID><PARENT>Duties &amp; Taxes</PARENT></LEDGER>
<LEDGER NAME="Input SGST"><GUID>g-6</GUID><PARENT>Duties &amp; Taxes</PARENT></LEDGER>
<LEDGER NAME="Paper Mills Pvt Ltd"><GUID>g-4</GUID><PARENT>Sundry Creditors</PARENT><MAPRIMARY>Sundry Creditors</MAPRIMARY><PARTYGSTIN>29aabcp1234q1z5</PARTYGSTIN></LEDGER>
<LEDGER NAME="Old Ledger"><GUID>g-5</GUID><PARENT>Office Costs</PARENT><ISDELETED>Yes</ISDELETED></LEDGER>
</COLLECTION></DATA></BODY></ENVELOPE>"""


VOUCHERS = """<ENVELOPE><BODY><DATA><COLLECTION>
<VOUCHER VCHTYPE="Purchase"><DATE>20250405</DATE><GUID>v-1</GUID><VOUCHERTYPENAME>Purchase</VOUCHERTYPENAME><MABASETYPE>Purchase</MABASETYPE>
 <VOUCHERNUMBER>12</VOUCHERNUMBER><REFERENCE>INV-77</REFERENCE><PARTYLEDGERNAME>Paper Mills Pvt Ltd</PARTYLEDGERNAME>
 <ALLLEDGERENTRIES.LIST><LEDGERNAME>Paper Mills Pvt Ltd</LEDGERNAME><ISPARTYLEDGER>Yes</ISPARTYLEDGER><AMOUNT>1180.00</AMOUNT>
   <BILLALLOCATIONS.LIST><NAME>INV-77</NAME><BILLTYPE>New Ref</BILLTYPE><AMOUNT>1180.00</AMOUNT></BILLALLOCATIONS.LIST></ALLLEDGERENTRIES.LIST>
 <ALLLEDGERENTRIES.LIST><LEDGERNAME>Stationery</LEDGERNAME><AMOUNT>-1000.00</AMOUNT></ALLLEDGERENTRIES.LIST>
 <ALLLEDGERENTRIES.LIST><LEDGERNAME>Input CGST</LEDGERNAME><AMOUNT>-90.00</AMOUNT></ALLLEDGERENTRIES.LIST>
 <ALLLEDGERENTRIES.LIST><LEDGERNAME>Input SGST</LEDGERNAME><AMOUNT>-90.00</AMOUNT></ALLLEDGERENTRIES.LIST>
</VOUCHER>
<VOUCHER VCHTYPE="Payment"><DATE>20250420</DATE><GUID>v-2</GUID><VOUCHERTYPENAME>Bank Payment</VOUCHERTYPENAME><MABASETYPE>Payment</MABASETYPE>
 <VOUCHERNUMBER>3</VOUCHERNUMBER>
 <ALLLEDGERENTRIES.LIST><LEDGERNAME>Paper Mills Pvt Ltd</LEDGERNAME><AMOUNT>-600.00</AMOUNT>
   <BILLALLOCATIONS.LIST><NAME>INV-77</NAME><BILLTYPE>Agst Ref</BILLTYPE><AMOUNT>-600.00</AMOUNT></BILLALLOCATIONS.LIST></ALLLEDGERENTRIES.LIST>
 <ALLLEDGERENTRIES.LIST><LEDGERNAME>HDFC Bank 1234</LEDGERNAME><AMOUNT>600.00</AMOUNT></ALLLEDGERENTRIES.LIST>
</VOUCHER>
</COLLECTION></DATA></BODY></ENVELOPE>"""


def b64(s: str) -> str:
    return base64.b64encode(s.encode("utf-8")).decode()


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


def login(c, email):
    r = c.post("/api/auth/login", json={"email": email, "password": PW})
    return {"Authorization": f"Bearer {r.json()['token']}"}


def run_jobs(c, key, answers):
    """Play the connector: take each queued job and answer it from `answers` by kind."""
    h = {"Authorization": f"Bearer {key}"}
    done = []
    while True:
        j = c.post("/api/tally-agent/next", headers=h).json()["job"]
        if not j:
            return done
        assert j["xml"].startswith("<ENVELOPE>")
        r = c.post(f"/api/tally-agent/jobs/{j['id']}", headers=h, json={"ok": True, "body_b64": b64(answers[j["kind"]])}).json()
        done.append((j["kind"], r["status"]))


def test_tally_connector_end_to_end(c):
    admin, staff = login(c, "admin@sreshta.local"), login(c, "staff@sreshta.local")
    assert c.post("/api/admin/tally/connectors", headers=staff, json={"name": "x"}).status_code == 403
    made = c.post("/api/admin/tally/connectors", headers=admin, json={"name": "Office server"}).json()
    key = made["key"]
    assert key.startswith("mak_") and "key" not in c.get("/api/admin/tally", headers=admin).json()["connectors"][0]
    assert c.post("/api/tally-agent/hello", headers={"Authorization": "Bearer mak_wrong"}, json={}).status_code == 401

    # heartbeat with Tally reachable -> the app asks for the open companies
    h = {"Authorization": f"Bearer {key}"}
    assert c.post("/api/tally-agent/hello", headers=h, json={"version": "1.0.0", "tally_ok": True, "product": "TallyPrime Server is Running"}).status_code == 200
    assert run_jobs(c, key, {"companies": COMPANIES}) == [("companies", "done")]
    ov = c.get("/api/admin/tally", headers=admin).json()
    assert ov["connectors"][0]["online"] and [x["name"] for x in ov["companies"]] == ["Acme Traders 2025-26", "Other & Co"]
    assert ov["companies"][0]["books_from"] == "2025-04-01"

    # a company set as Tally, mapped to its Tally company
    cid = c.post("/api/admin/clients", headers=admin, json={"name": "Acme Traders"}).json()["id"]
    oid = c.post(f"/api/admin/clients/{cid}/orgs", headers=admin, json={"name": "Acme Traders", "provider": "tally"}).json()["id"]
    assert c.post(f"/api/orgs/{oid}/tally/sync", headers=admin).status_code == 409  # not mapped yet
    assert c.put(f"/api/admin/orgs/{oid}/tally-company", headers=staff, json={"company": "Acme Traders 2025-26"}).status_code == 403
    assert c.put(f"/api/admin/orgs/{oid}/tally-company", headers=admin, json={"company": "Acme Traders 2025-26"}).status_code == 200

    # staff with Prepare syncs; the connector answers groups then ledgers
    sid = next(u["id"] for u in c.get("/api/admin/users", headers=admin).json() if u["email"] == "staff@sreshta.local")
    perms = [f"{m}:{a}" for m in ("banking", "bills", "sales") for a in ("view", "prepare")]
    c.put(f"/api/admin/users/{sid}/grants", headers=admin, json={"client_id": cid, "permissions": perms})
    st = c.post(f"/api/orgs/{oid}/tally/sync", headers=staff).json()
    assert st["pending"] and st["company_open"]
    assert run_jobs(c, key, {"groups": GROUPS, "ledgers": LEDGERS}) == [("groups", "done"), ("ledgers", "done")]
    st = c.get(f"/api/orgs/{oid}/tally", headers=staff).json()
    assert not st["pending"] and st["last_sync"]["accounts"] == 4 and st["last_sync"]["vendors_added"] == 1

    accounts = {a["name"]: a for a in c.get(f"/api/admin/orgs/{oid}/ledger-accounts", headers=admin).json()}
    assert set(accounts) == {"HDFC Bank 1234", "Stationery", "Input CGST", "Input SGST"}
    assert accounts["Stationery"]["account_type"] == "Expense"  # Office Costs > Indirect Expenses
    assert accounts["HDFC Bank 1234"]["account_type"] == "Bank"
    deps = [d["name"] for d in c.get(f"/api/admin/orgs/{oid}/deposit-accounts", headers=admin).json()]
    assert deps == ["HDFC Bank 1234"]

    # Tally reports an error (company not open) -> the sync fails with Tally's words, nothing changes
    c.post(f"/api/orgs/{oid}/tally/sync", headers=staff)
    err = "<ENVELOPE><BODY><DATA><LINEERROR>Could not find Company 'Acme Traders 2025-26'</LINEERROR></DATA></BODY></ENVELOPE>"
    run_jobs(c, key, {"groups": err, "ledgers": err})
    assert "Could not find Company" in c.get(f"/api/orgs/{oid}/tally", headers=staff).json()["last_sync"]["error"]

    # Read vouchers: a purchase bill and its part payment become books files the GST audit reads
    st = c.post(f"/api/orgs/{oid}/tally/vouchers", headers=admin, json={"date_from": "2025-04-01", "date_to": "2025-04-30"}).json()
    assert [v["from"] for v in st["vouchers"]] == ["2025-04-01"]
    assert run_jobs(c, key, {"groups": GROUPS, "ledgers": LEDGERS, "vouchers": VOUCHERS}) == [("groups", "done"), ("ledgers", "done"), ("vouchers", "done")]
    st = c.get(f"/api/orgs/{oid}/tally", headers=admin).json()
    assert st["vouchers"][0]["kept"]["bill"] == 1 and st["vouchers"][0]["kept"]["vendorpayment"] == 1
    files = c.get(f"/api/orgs/{oid}/books-files", headers=admin).json()["files"]
    assert {f["kind"] for f in files} >= {"bill", "vendorpayment", "itcledger"}
    from app.audit import registers as reg
    from app.core.db import session_factory, set_tenant
    with session_factory()() as db:
        set_tenant(db, None, True)
        b = reg.assemble(reg.stored(db, oid))
    bill = b["bill"][0]
    assert bill["number"] == "INV-77" and bill["party"] == "Paper Mills Pvt Ltd" and bill["gstin"] == "29AABCP1234Q1Z5"
    assert bill["total"] == 1180.0 and bill["heads"] == {"igst": 0.0, "cgst": 90.0, "sgst": 90.0, "cess": 0.0}
    assert bill["lines"][0]["taxable"] == 1000.0 and bill["lines"][0]["tax_pct"] == 18.0
    assert bill["payments"] == [{"date": "2025-04-20", "amount": 600.0}] and bill["balance"] == 580.0
    c.put(f"/api/admin/clients/{cid}", headers=admin, json={"name": "Acme Traders", "gstin": "29AABCA1234A1Z5"})
    r = c.post(f"/api/clients/{cid}/audit-runs", headers=admin, json={"org_id": oid, "period_from": "2025-04-01", "period_to": "2025-04-30", "source": "upload"})
    assert r.status_code == 200, r.text
    import time
    for _ in range(300):
        run = c.get(f"/api/audit-runs/{r.json()['id']}", headers=admin).json()
        if run["status"] != "running":
            break
        time.sleep(0.1)
    assert run["status"] == "ready", (run.get("error"), run.get("stats"))
    from sqlalchemy import text
    with session_factory()() as db:  # Tally voucher GUIDs run to 45+ characters
        assert db.execute(text("select character_maximum_length from information_schema.columns where table_name='audit_findings' "
                               "and column_name='zoho_id'")).scalar() >= 100

    # withdrawing the key locks the connector out
    assert c.delete(f"/api/admin/tally/connectors/{made['id']}", headers=admin).status_code == 200
    assert c.post("/api/tally-agent/hello", headers=h, json={}).status_code == 401


def test_connector_download_has_server_and_bom(c):
    import io
    import zipfile

    admin = login(c, "admin@sreshta.local")
    r = c.get("/api/admin/tally/connector.zip", headers=admin)
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = sorted(n.split("/")[-1] for n in z.namelist())
    assert names == ["README.txt", "connector.ps1", "install.cmd", "install.ps1", "uninstall.ps1"]
    cmd = z.read("MyAccountantTallyConnector/install.cmd")
    assert b"\r\n" in cmd and not cmd.startswith(b"\xef\xbb\xbf")  # cmd.exe needs CRLF and no BOM
    inst = z.read("MyAccountantTallyConnector/install.ps1")
    assert inst.startswith(b"\xef\xbb\xbf") and b"__SERVER_URL__" not in inst


def test_utf16_answer_and_odd_characters():
    raw = ('<ENVELOPE><COMPANY NAME="Sri Lakshmi &#4; Stores"><GUID>x</GUID></COMPANY></ENVELOPE>').encode("utf-16")
    root = xmlio.parse(xmlio.decode(base64.b64encode(raw).decode()))
    assert xmlio.read_companies(root)[0]["name"] == "Sri Lakshmi  Stores"


def test_ledger_gst_details_old_and_tallyprime3_layouts():
    """Tally.ERP 9 / TallyPrime < 3 keep PARTYGSTIN on the ledger; TallyPrime 3+ keeps dated LEDGSTREGDETAILS.LIST."""
    xml = """<ENVELOPE><BODY><DATA><COLLECTION>
      <LEDGER NAME="Old Style Traders"><PARENT>Sundry Creditors</PARENT><PARTYGSTIN>29aabcu9603r1zm</PARTYGSTIN>
        <GSTREGISTRATIONTYPE>Regular</GSTREGISTRATIONTYPE><LEDSTATENAME>Karnataka</LEDSTATENAME></LEDGER>
      <LEDGER NAME="New Style LLP"><PARENT>Sundry Creditors</PARENT><INCOMETAXNUMBER>AAKFN1234C</INCOMETAXNUMBER>
        <LEDGSTREGDETAILS.LIST><APPLICABLEFROM>20170701</APPLICABLEFROM><GSTREGISTRATIONTYPE>Composition</GSTREGISTRATIONTYPE><GSTIN>27AAKFN1234C1Z1</GSTIN></LEDGSTREGDETAILS.LIST>
        <LEDGSTREGDETAILS.LIST><APPLICABLEFROM>20230401</APPLICABLEFROM><GSTREGISTRATIONTYPE>Regular</GSTREGISTRATIONTYPE><GSTIN>29AAKFN1234C1Z5</GSTIN><STATE>Karnataka</STATE></LEDGSTREGDETAILS.LIST>
        <LEDMAILINGDETAILS.LIST><APPLICABLEFROM>20170701</APPLICABLEFROM><STATE>Maharashtra</STATE></LEDMAILINGDETAILS.LIST>
      </LEDGER>
      <LEDGER NAME="Unregistered Supplier"><PARENT>Sundry Creditors</PARENT><PARTYGSTIN>NA</PARTYGSTIN></LEDGER>
    </COLLECTION></DATA></BODY></ENVELOPE>"""
    rows = {r["name"]: r for r in xmlio.read_ledgers(xmlio.parse(xml))}
    assert rows["Old Style Traders"]["gstin"] == "29AABCU9603R1ZM" and rows["Old Style Traders"]["state"] == "Karnataka"
    assert rows["New Style LLP"]["gstin"] == "29AAKFN1234C1Z5" and rows["New Style LLP"]["gst_type"] == "Regular"
    assert rows["New Style LLP"]["state"] == "Karnataka" and rows["New Style LLP"]["pan"] == "AAKFN1234C"
    assert rows["Unregistered Supplier"]["gstin"] is None
    assert "<NATIVEMETHOD>LedGSTRegDetails</NATIVEMETHOD>" in xmlio.ledgers_request("X")


def test_vouchers_with_udf_fields_and_journal_purchases():
    from app.tally import books

    xml = """<ENVELOPE><BODY><DATA><COLLECTION>
    <VOUCHER><DATE>20250610</DATE><GUID>j-1</GUID><VOUCHERTYPENAME>Journal</VOUCHERTYPENAME><MABASETYPE>Journal</MABASETYPE>
     <VOUCHERNUMBER>45</VOUCHERNUMBER><NARRATION>Bill 88 of Wood Works</NARRATION>
     <UDF:VCHREMARKS.LIST DESC="`VchRemarks`" ISLIST="YES" TYPE="String" INDEX="30"><UDF:VCHREMARKS DESC="`VchRemarks`">x</UDF:VCHREMARKS></UDF:VCHREMARKS.LIST>
     <ALLLEDGERENTRIES.LIST><LEDGERNAME>Wood Works</LEDGERNAME><AMOUNT>11800.00</AMOUNT>
       <BILLALLOCATIONS.LIST><NAME>88</NAME><BILLTYPE>New Ref</BILLTYPE><AMOUNT>11800.00</AMOUNT></BILLALLOCATIONS.LIST></ALLLEDGERENTRIES.LIST>
     <ALLLEDGERENTRIES.LIST><LEDGERNAME>Site Expenses</LEDGERNAME><AMOUNT>-10000.00</AMOUNT></ALLLEDGERENTRIES.LIST>
     <ALLLEDGERENTRIES.LIST><LEDGERNAME>Input IGST</LEDGERNAME><AMOUNT>-1800.00</AMOUNT></ALLLEDGERENTRIES.LIST>
    </VOUCHER>
    <VOUCHER><DATE>20250612</DATE><GUID>j-2</GUID><VOUCHERTYPENAME>Journal</VOUCHERTYPENAME><MABASETYPE>Journal</MABASETYPE>
     <VOUCHERNUMBER>46</VOUCHERNUMBER><NARRATION>Electricity Bill April, May, June</NARRATION>
     <ALLLEDGERENTRIES.LIST><LEDGERNAME>Electricity Charges</LEDGERNAME><AMOUNT>-5000.00</AMOUNT></ALLLEDGERENTRIES.LIST>
     <ALLLEDGERENTRIES.LIST><LEDGERNAME>Outstanding Expenses</LEDGERNAME><AMOUNT>5000.00</AMOUNT></ALLLEDGERENTRIES.LIST>
    </VOUCHER>
    </COLLECTION></DATA></BODY></ENVELOPE>"""
    vs = xmlio.read_vouchers(xmlio.parse(xml))
    primary = {"Wood Works": "sundry creditors", "Site Expenses": "direct expenses", "Input IGST": "duties & taxes",
               "Electricity Charges": "indirect expenses", "Outstanding Expenses": "current liabilities"}
    b = books.build(vs, primary, {})
    assert len(b["bill"]) == 1
    bill = b["bill"][0]
    assert bill["party"] == "Wood Works" and bill["id"] == "88" and bill["total"] == 11800.0 and bill["heads"]["igst"] == 1800.0
    assert b["vendorpayment"] == []  # the bill's own allocation is not a payment
    d = books.describe(vs, primary)
    assert d["by_base"] == {"journal": 2} and d["not_taken"][0]["number"] == "46"  # a provision without GST is not a document


def test_jobs_go_only_to_a_pc_with_the_company_open(c):
    """One connector per staff PC: a company's work goes only to a connector whose Tally has it open, else it waits."""
    admin = login(c, "admin@sreshta.local")
    one = c.post("/api/admin/tally/connectors", headers=admin, json={"name": "Server"}).json()
    two = c.post("/api/admin/tally/connectors", headers=admin, json={"name": "Ravi PC"}).json()
    h1, h2 = ({"Authorization": f"Bearer {x['key']}"} for x in (one, two))
    secret = """<ENVELOPE><BODY><DATA><COLLECTION><COMPANY NAME="Locked Co  Pvt Ltd"><GUID>z-9</GUID></COMPANY></COLLECTION></DATA></BODY></ENVELOPE>"""
    plain = """<ENVELOPE><BODY><DATA><COLLECTION><COMPANY NAME="Open Co"><GUID>z-8</GUID></COMPANY></COLLECTION></DATA></BODY></ENVELOPE>"""
    empty = "<ENVELOPE><BODY><DATA><COLLECTION></COLLECTION></DATA></BODY></ENVELOPE>"
    for h in (h1, h2):
        c.post("/api/tally-agent/hello", headers=h, json={"tally_ok": True, "host": "PC"})
    assert run_jobs(c, one["key"], {"companies": plain}) == [("companies", "done")]
    assert run_jobs(c, two["key"], {"companies": secret}) == [("companies", "done")]

    cid = c.post("/api/admin/clients", headers=admin, json={"name": "Locked Co"}).json()["id"]
    oid = c.post(f"/api/admin/clients/{cid}/orgs", headers=admin, json={"name": "Locked Co", "provider": "tally"}).json()["id"]
    assert c.put(f"/api/admin/orgs/{oid}/tally-company", headers=admin, json={"company": "Locked Co Pvt Ltd"}).status_code == 200
    ov = c.get("/api/admin/tally", headers=admin).json()
    assert next(o for o in ov["orgs"] if o["org_id"] == oid)["open_on"].startswith("Ravi PC")

    st = c.post(f"/api/orgs/{oid}/tally/sync", headers=admin).json()
    assert st["company_open"] and st["open_on"].startswith("Ravi PC")
    assert c.post("/api/tally-agent/next", headers=h1).json()["job"] is None  # the server doesn't have it open
    assert [k for k, _ in run_jobs(c, two["key"], {"groups": GROUPS, "ledgers": LEDGERS})] == ["groups", "ledgers"]

    # Ravi closes the company: work waits, and is not handed to the server
    from app.core.db import session_factory, set_tenant
    from app.models import TallyConnector
    with session_factory()() as db:
        set_tenant(db, None, True)
        db.get(TallyConnector, two["id"]).companies_at = None
        db.commit()
    c.post("/api/tally-agent/hello", headers=h2, json={"tally_ok": True})
    assert run_jobs(c, two["key"], {"companies": empty}) == [("companies", "done")]
    st = c.post(f"/api/orgs/{oid}/tally/sync", headers=admin).json()
    assert not st["company_open"] and st["open_on"] is None
    assert c.post("/api/tally-agent/next", headers=h1).json()["job"] is None
    assert c.post("/api/tally-agent/next", headers=h2).json()["job"] is None
    assert next(o for o in c.get("/api/admin/tally", headers=admin).json()["orgs"] if o["org_id"] == oid)["waiting"] == 2

    # withdrawing Ravi's key leaves the company's work waiting; when it is opened on another PC, that PC takes it
    assert c.delete(f"/api/admin/tally/connectors/{two['id']}", headers=admin).status_code == 200
    with session_factory()() as db:
        set_tenant(db, None, True)
        db.get(TallyConnector, one["id"]).companies_at = None
        db.commit()
    c.post("/api/tally-agent/hello", headers=h1, json={"tally_ok": True})
    both = secret.replace("</COLLECTION>", '<COMPANY NAME="Open Co"/></COLLECTION>')
    assert [k for k, _ in run_jobs(c, one["key"], {"companies": both, "groups": GROUPS, "ledgers": LEDGERS})] == ["companies", "groups", "ledgers"]
    c.delete(f"/api/admin/tally/connectors/{one['id']}", headers=admin)


def test_same_company_open_on_two_pcs_job_claimed_once(c, monkeypatch):
    """Multi-user Tally: two PCs with the same company open; one job goes to exactly one of them."""
    admin = login(c, "admin@sreshta.local")
    a = c.post("/api/admin/tally/connectors", headers=admin, json={"name": "PC A"}).json()
    b = c.post("/api/admin/tally/connectors", headers=admin, json={"name": "PC B"}).json()
    ha, hb = ({"Authorization": f"Bearer {x['key']}"} for x in (a, b))
    shared = """<ENVELOPE><BODY><DATA><COLLECTION><COMPANY NAME="Shared Co"><GUID>s-1</GUID></COMPANY></COLLECTION></DATA></BODY></ENVELOPE>"""
    c.post("/api/tally-agent/hello", headers=ha, json={"tally_ok": True, "writes": False})
    c.post("/api/tally-agent/hello", headers=hb, json={"tally_ok": True, "writes": True})
    run_jobs(c, a["key"], {"companies": shared})
    run_jobs(c, b["key"], {"companies": shared})
    cid = c.post("/api/admin/clients", headers=admin, json={"name": "Shared Co"}).json()["id"]
    oid = c.post(f"/api/admin/clients/{cid}/orgs", headers=admin, json={"name": "Shared Co", "provider": "tally"}).json()["id"]
    c.put(f"/api/admin/orgs/{oid}/tally-company", headers=admin, json={"company": "Shared Co"})
    row = next(o for o in c.get("/api/admin/tally", headers=admin).json()["orgs"] if o["org_id"] == oid)
    assert "PC A" in row["open_on"] and "PC B" in row["open_on"] and row["post_ok"]

    # both PCs see the same queued job; the one that claims second gets nothing
    from app.tally import service
    real_take = service.take
    c.post(f"/api/orgs/{oid}/tally/sync", headers=admin)
    first = c.post("/api/tally-agent/next", headers=ha).json()["job"]
    assert first["kind"] == "groups"
    from app.models import TallyJob
    stale = {"done": False}

    def take_stale(db, conn, skip=None):  # PC B read the queue before PC A's claim landed
        if not stale["done"]:
            stale["done"] = True
            return db.get(TallyJob, first["id"])
        return real_take(db, conn, skip)
    monkeypatch.setattr(service, "take", take_stale)
    second = c.post("/api/tally-agent/next", headers=hb).json()["job"]
    assert second is None or second["id"] != first["id"]
    monkeypatch.setattr(service, "take", real_take)
    for x in (a, b):
        c.delete(f"/api/admin/tally/connectors/{x['id']}", headers=admin)
