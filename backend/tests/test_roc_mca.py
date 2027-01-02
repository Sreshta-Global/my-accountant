"""ROC > Company record: details from MCA by CIN, and from MCA's own page. data.gov.in and Verizol are played by the test. Made-up companies."""

import io
import logging
from datetime import date

import httpx
import pytest
from openpyxl import Workbook, load_workbook

from app.roc import mca
from app.roc import sheet as sh
from tests.test_roc import c, login, put  # noqa: F401
from tests.test_roc_call import ok

CIN = "U10790KA2021PTC000077"
KEY = "abcdef0123456789abcdef0123456789"
ROW = {"CIN": CIN, "CompanyName": "SAMPLE MILLS PRIVATE LIMITED", "CompanyROCcode": "ROC Bangalore", "CompanyCategory": "Company limited by shares", "CompanySubCategory": "Non-government company", "CompanyClass": "Private", "AuthorizedCapital": "1000000.00", "PaidupCapital": "500000.00",
       "CompanyRegistrationdate_date": "2021-06-01", "Registered_Office_Address": "1 SAMPLE STREET,  JAYANAGAR,KARNATAKA,Karnataka,560011-India", "Listingstatus": "Unlisted", "CompanyStatus": "Active", "CompanyIndustrialClassification": "Food"}
HEAD = [("CIN", CIN), ("Company Name", "SAMPLE MILLS PRIVATE LIMITED"), ("ROC Name", "ROC Bengaluru"), ("Registration Number", "000077"), ("Date of Incorporation", "01/06/2021"), ("Email Id", "office[at]samplemills[dot]example"), ("Registered Address", "1 Sample Street, Jayanagar, Karnataka, India - 560011"),
        ("Address at which the books of account are maintained", "-"), ("Listed in Stock Exchange(s) (Y/N)", "No"), ("Category of Company", "Company limited by shares"), ("Subcategory of the Company", "Non-government company"), ("Class of Company", "Private"), ("ACTIVE compliance", "ACTIVE Compliant"),
        ("Authorised Capital (Rs)", "10,00,000"), ("Paid up Capital (Rs)", "5,00,000"), ("Date of last AGM", "30/09/2025"), ("Date of Balance Sheet", "31/03/2025"), ("Company Status", "Active")]
CHARGES = [["SNo", "SRN", "Charge Id", "Charge Holder Name", "Date of Creation", "Date of Modification", "Date of Satisfaction", "Amount", "Address"],
           ["1", "AA0000001", "100000001", "Sample Bank Limited", "10/08/2022", "-", "-", "25,00,000.00", "9 Sample Road, Bengaluru, 560001"], ["2", "AA0000002", "100000002", "Sample Finance Limited", "05/01/2023", "14/02/2024", "20/12/2025", "10,00,000.00", "7 Sample Road, Mumbai, 400001"]]
PEOPLE = [["Sr. No", "DIN/PAN", "Name", "Designation", "Date of Appointment", "Cessation Date", "Signatory"], ["1", "00000071", "ASHA SAMPLE", "Director", "01/06/2021", "-", "Yes"], ["2", "00000072", "KIRAN SAMPLE", "Managing Director", "15/07/2022", "-", "Yes"], ["3", "*****0001A", "MEENA SAMPLE", "CFO", "01/04/2023", "-", "Yes"], ["4", "00000073", "RAVI SAMPLE", "Director", "01/06/2021", "31/03/2024", "No"]]
TABBED = "\n".join(["Company Information", "Index of Charges", "Director Details", *("\t".join(x) for x in HEAD), "Index of Charges", *("\t".join(x) for x in CHARGES), "Director/Signatory Details", *("\t".join(x) for x in PEOPLE), "Back"])
LINED = "\n".join(["Company Information", "Index of Charges", "Director Details", *(y for x in HEAD for y in x), "Index of Charges", *(y for x in CHARGES for y in x), "Director/Signatory Details", *(y for x in PEOPLE for y in x)])


def answer(monkeypatch, body, status=200):
    asked = []

    def get(url, params, headers, timeout):
        asked.append(params)
        if isinstance(body, Exception):
            raise body
        return httpx.Response(status, json=body(params) if callable(body) else body)
    monkeypatch.setattr(mca.httpx, "get", get)
    return asked


def open_data(params):
    got = [x for x in (ROW, {**ROW, "CIN": mca.TEST}) if x["CIN"] == params["filters[CIN]"]] if params["api-key"] == KEY else None
    return {"error": "Key not authorised"} if got is None else {"updated_date": "2026-12-31T14:35:11Z", "records": got}


def test_numbers():
    assert mca.number(" u10790ka2021ptc000077 ") == CIN and mca.number("aaa1234") == "AAA-1234" and mca.number("AAA–1234") == "AAA-1234"
    for bad in ("", "U10790KA2021PTC00007", "1234"):
        with pytest.raises(mca.Bad):
            mca.number(bad)
    assert [mca.kind(x) for x in (CIN, "AAA-1234", CIN.replace("PTC", "OPC"), CIN.replace("PTC", "PLC"), CIN.replace("PTC", "NPL"))] == ["private_company", "llp", "opc", "public", ""]
    assert mca.same_name("SAMPLE & SONS PRIVATE LIMITED", "Sample and Sons Pvt. Ltd.") and not mca.same_name("Sample Mills Private Limited", "Sample Foods Private Limited")


@pytest.mark.parametrize("page", [TABBED, LINED, TABBED.replace("\t", "    ")], ids=["tabs", "lines", "spaces"])
def test_the_page_is_read_however_it_was_copied(page):
    f = mca.read(page)
    assert (f["cin"], f["name"], f["type"], f["roc"], f["incorporated"], f["email"]) == (CIN, "SAMPLE MILLS PRIVATE LIMITED", "private_company", "Bengaluru", "2021-06-01", "office@samplemills.example")
    assert f["office"] == "1 Sample Street, Jayanagar, Karnataka, 560011" and (f["authorised"], f["paid_up"], f["agm_on"], f["balance_on"], f["status"]) == ("1000000.00", "500000.00", "2025-09-30", "2025-03-31", "Active")
    assert [(d["din"], d["name"], d["post"], d["from"], d["to"]) for d in f["directors"]] == [("00000071", "ASHA SAMPLE", "Director", "2021-06-01", ""), ("00000072", "KIRAN SAMPLE", "Managing Director", "2022-07-15", ""), ("", "MEENA SAMPLE", "CFO", "2023-04-01", ""), ("00000073", "RAVI SAMPLE", "Director", "2021-06-01", "2024-03-31")]
    assert [(x["charge_id"], x["holder"], x["on"], x["changed"], x["paid"], x["amount"], x["address"][:13]) for x in f["charges"]] == [("100000001", "Sample Bank Limited", "2022-08-10", "", "", "2500000.00", "9 Sample Road"), ("100000002", "Sample Finance Limited", "2023-01-05", "2024-02-14", "2025-12-20", "1000000.00", "7 Sample Road")]


def test_odd_pages():
    with pytest.raises(mca.Bad):
        mca.read("Hello\nThis is a letter")
    assert mca.read("CIN\n" + CIN + "\nDate of Incorporation\n06/13/2021")["incorporated"] == "2021-06-13"  # month first
    only = mca.read("DIN/PAN\tName\tDesignation\tDate of Appointment\n71\tx\ty\t01/01/2020\n00000071\tASHA\tDirector\t01/02/2020")
    assert only["cin"] == "" and [d["name"] for d in only["directors"]] == ["ASHA"] and only["charges"] is None
    llp = mca.read("LLPIN\nAAA-1234\nLLP Name\nSAMPLE LLP\nNumber of Partners\n2\nTotal Obligation of Contribution\n100000")
    assert llp["type"] == "llp" and llp["name"] == "SAMPLE LLP"


def test_the_key_stays_out_of_the_log_and_errors(monkeypatch):
    logged = [mca._NoKey().filter(logging.LogRecord("httpx", logging.INFO, "", 0, "HTTP Request: %s %s", ("GET", u), None)) for u in (f"{mca.URL}?api-key={KEY}", "https://other.example")]
    assert logged == [False, True] and any(isinstance(f, mca._NoKey) for f in logging.getLogger("httpx").filters)
    for body, status, word in ((httpx.ReadTimeout(f"x {KEY}"), 200, "did not answer"), ({"error": "Rate limit exceeded"}, 429, "too many"), ({"error": "Key not authorised"}, 403, "does not accept"), ({"records": []}, 200, "not in the open data"), ({"records": [{**ROW, "CIN": "U1"}]}, 200, "not in the open data"), ({"x": 1}, 500, "could not give")):
        answer(monkeypatch, body, status)
        with pytest.raises(mca.Bad, match=word) as e:
            mca.fetch(KEY, CIN)
        assert KEY not in str(e.value) and e.value.__cause__ is None


@pytest.fixture(scope="module")
def w(c):  # noqa: F811
    h = login(c, "admin@sreshta.local")
    made = {"admin": h}
    for k, name in (("co", "Sample Mills Pvt Ltd"), ("two", "Other Mills Private Limited")):
        made[k] = ok(c.post("/api/admin/clients", headers=h, json={"name": name}))["id"]
    for who, can in (("see", ["bills:view"]), ("make", ["bills:view", "bills:prepare"])):
        uid = ok(c.post("/api/admin/users", headers=h, json={"name": who, "email": f"{who}@mcafetch.test", "password": "Something-1234"}))["id"]
        for k in ("co", "two"):
            ok(c.put(f"/api/admin/users/{uid}/grants", headers=h, json={"client_id": made[k], "permissions": can}))
        made[who] = login_as(c, f"{who}@mcafetch.test")
    return made


def login_as(c, email):  # noqa: F811
    return {"Authorization": "Bearer " + ok(c.post("/api/auth/login", json={"email": email, "password": "Something-1234"}))["token"]}


def test_by_cin_from_the_key_to_the_record(c, w, monkeypatch):  # noqa: F811
    at, asked = f"/api/roc/clients/{w['co']}", answer(monkeypatch, open_data)
    clients = len(c.get("/api/roc/companies", headers=w["admin"]).json()["not_started"])
    assert c.post(at + "/mca/fetch", headers=w["make"], json={"no": CIN}).status_code == 409 and not asked  # no key yet
    assert c.put("/api/roc/mca/key/data_gov", headers=w["make"], json={"key": KEY}).status_code == 403
    for bad in ("short", "x" * 40):
        assert c.put("/api/roc/mca/key/data_gov", headers=w["admin"], json={"key": bad}).status_code == 400
    ok(c.put("/api/roc/mca/key/data_gov", headers=w["admin"], json={"key": f" {KEY}\n"}))
    r = c.get("/api/roc/mca/key", headers=w["make"])
    assert r.json()["data_gov"]["set"] and not r.json()["can_change"] and KEY not in r.text
    assert c.post(at + "/mca/fetch", headers=w["see"], json={"no": CIN}).status_code == 403
    assert c.post(at + "/mca/fetch", headers=w["make"], json={"no": "U1"}).status_code == 400
    d = ok(c.post(at + "/mca/fetch", headers=w["make"], json={"no": CIN.lower()}))
    assert not d["started"] and d["same_name"] and [x["key"] for x in d["rows"] if x["tick"]] == ["cin", "type", "incorporated", "roc", "office"] and d["found"]["as_on"] == "2026-12-31"
    assert not c.get(at, headers=w["see"]).json()["started"]  # reading changes nothing
    body = {"name": d["found"]["name"], "details": {x["key"]: x["value"] for x in d["rows"]}, "facts": {k: v for k, v in d["found"].items() if isinstance(v, str)}}
    assert c.post(at + "/mca/take", headers=w["see"], json=body).status_code == 403
    assert ok(c.post(at + "/mca/take", headers=w["make"], json=body)) == {"started": True, "details": 5, "people": 0, "drafts": 0, "recorded": 0}
    now = c.get(at, headers=w["see"]).json()
    assert (now["cin"], now["incorporated"], now["office"], now["type"]) == (CIN, "2021-06-01", "1 SAMPLE STREET, JAYANAGAR, KARNATAKA, 560011", "private_company") and now["mca"]["status"] == "Active" and now["mca"]["authorised"] == "1000000.00"
    ok(c.put(at, headers=w["make"], json={**{k: now[k] for k in ("type", "small", "cin", "incorporated", "roc", "office")}, "email": "me@example.com"}))
    assert c.get(at, headers=w["see"]).json()["mca"]["status"] == "Active"  # stays when the details are changed by hand
    again = ok(c.post(at + "/mca/fetch", headers=w["make"], json={"no": CIN}))
    assert all(x["same"] and not x["tick"] for x in again["rows"])
    assert len(c.get("/api/roc/companies", headers=w["admin"]).json()["not_started"]) == clients - 1  # no client was made


def test_directors_and_charges_become_drafts(c, w):  # noqa: F811
    at = f"/api/roc/clients/{w['co']}"
    d = ok(c.post(at + "/mca/page", headers=w["make"], json={"text": TABBED}))
    assert [(x["name"], x["state"], x["tick"]) for x in d["found"]["directors"]] == [("ASHA SAMPLE", "new", True), ("KIRAN SAMPLE", "new", True), ("MEENA SAMPLE", "new", True), ("RAVI SAMPLE", "new", False)]
    assert [(x["charge_id"], x["state"], x["tick"]) for x in d["found"]["charges"]] == [("100000001", "new", True), ("100000002", "new", False)] and "14-02-2024" in d["found"]["charges"][1]["note"]
    email = next(x for x in d["rows"] if x["key"] == "email")
    assert not email["same"] and not email["tick"]  # the record has another one: kept unless it is ticked
    body = {"name": d["found"]["name"], "directors": [{k: x[k] or None for k in ("from", "to")} | {k: x[k] for k in ("name", "din", "pan", "post")} for x in d["found"]["directors"]], "charges": [{"charge_id": x["charge_id"], "holder": x["holder"], "address": x["address"], "amount": x["amount"], "on": x["on"], "paid": x["paid"] or None} for x in d["found"]["charges"]]}
    assert ok(c.post(at + "/mca/take", headers=w["make"], json=body)) == {"started": False, "details": 0, "people": 4, "drafts": 8, "recorded": 0}
    now = c.get(at, headers=w["see"]).json()
    assert now["directors"] == [] and now["charges"] == [] and len(now["events"]) == 8 and all(e["confirmed_at"] is None for e in now["events"])
    assert ok(c.post(at + "/mca/take", headers=w["make"], json=body))["drafts"] == 0  # twice makes no second draft
    for e in sorted(now["events"], key=lambda e: (e["on"], e["id"])):
        ok(c.post(f"/api/roc/events/{e['id']}/confirm", headers=w["admin"]))
    now = c.get(at, headers=w["see"]).json()
    assert len([x for x in now["directors"] if not x["to"]]) == 3 and [bool(x["ended"]) for x in now["charges"]] == [False, True]
    d = ok(c.post(at + "/mca/page", headers=w["make"], json={"text": TABBED.replace("15/07/2022\t-", "15/07/2022\t30/11/2026").replace("1\t00000071\tASHA SAMPLE\tDirector\t01/06/2021\t-\tYes\n", "")}))
    assert {x["name"]: x["state"] for x in d["found"]["directors"]} == {"KIRAN SAMPLE": "left", "MEENA SAMPLE": "in", "RAVI SAMPLE": "in"} and any("ASHA SAMPLE is a director in the record" in n for n in d["notes"]) and {x["state"] for x in d["found"]["charges"]} == {"in"}


def test_an_excel_file_and_another_company(c, w):  # noqa: F811
    at, wb = f"/api/roc/clients/{w['two']}", Workbook()
    for x in (*HEAD, *PEOPLE):
        wb.active.append(x)
    f = io.BytesIO()
    wb.save(f)
    assert c.post(at + "/mca/file", headers=w["make"], files={"file": ("x.xlsx", b"no")}).status_code == 400
    d = ok(c.post(at + "/mca/file", headers=w["make"], files={"file": ("x.xlsx", f.getvalue())}))
    assert not d["same_name"] and len(d["found"]["directors"]) == 4 and d["found"]["charges"] is None
    body = {"name": d["found"]["name"], "details": {x["key"]: x["value"] for x in d["rows"]}}
    assert c.post(at + "/mca/take", headers=w["make"], json=body).status_code == 409  # another name: asked first
    del body["details"]["incorporated"]
    assert c.post(at + "/mca/take", headers=w["make"], json={**body, "sure": True}).status_code == 400
    assert not c.get(at, headers=w["see"]).json()["started"]
    ok(c.delete("/api/roc/mca/key/data_gov", headers=w["admin"]))
    assert not c.get("/api/roc/mca/key", headers=w["make"]).json()["data_gov"]["set"]


def test_an_llp_takes_people_but_no_drafts(c, w):  # noqa: F811
    at = f"/api/roc/clients/{w['two']}"
    page = "LLPIN\nAAA-1234\nLLP Name\nOTHER MILLS LLP\nDate of Incorporation\n01/06/2021\nDIN/PAN\tName\tDesignation\tDate of Appointment\tCessation Date\n00000081\tTARA SAMPLE\tDesignated Partner\t01/06/2021\t-"
    d = ok(c.post(at + "/mca/page", headers=w["make"], json={"text": page}))
    x = d["found"]["directors"][0]
    got = ok(c.post(at + "/mca/take", headers=w["make"], json={"name": d["found"]["name"], "sure": True, "details": {x["key"]: x["value"] for x in d["rows"]}, "directors": [{"name": x["name"], "din": x["din"], "post": x["post"], "from": x["from"]}]}))
    assert got == {"started": True, "details": 3, "people": 1, "drafts": 0, "recorded": 0} and c.get(at, headers=w["see"]).json()["type"] == "llp"


VZ = "vz_live_abcdef0123456789"
FIRM = {"cin": CIN, "company_name": "SAMPLE MILLS PRIVATE LIMITED", "status": "STRUCK_OFF", "incorporation_date": "2021-06-01", "category": "Company limited by Shares", "sub_category": "Non-govt company", "class": "Private", "roc": "RoC-Bangalore", "listed": False, "activity": "Food", "authorized_capital": 1000000, "paid_up_capital": 500000,
        "state": "Karnataka", "district": "Bengaluru Urban", "pincode": "560011", "contact": {"address": "1 Sample Street, Jayanagar, Bengaluru", "email": "of*****@samplemills.example", "phone": None, "website": None}, "last_updated": "2026-12-20T04:12:00Z",
        "directors": [{"din": "00000091", "name": "ASHA SAMPLE", "designation": "Director", "appointment_date": "2021-06-01"}, {"din": "00000092", "name": "KIRAN SAMPLE", "designation": None, "appointment_date": "2022-07-15"}]}
LLP = {"llpin": "AAA-1234", "llp_name": "SAMPLE LLP", "status": "ACTIVE", "incorporation_date": "2021-06-01", "address": "1 Sample Street, Bengaluru", "state": "Karnataka", "district": None, "pincode": "560011", "activity": "Food", "contribution": 100000, "last_updated": None, "partners_total": 5,
       "partners": [{"din": "00000081", "name": "TARA SAMPLE", "status": "ACTIVE", "joined_on": "2021-06-01", "left_on": None}, {"din": None, "name": "SAMPLE HOLDINGS LIMITED", "status": "ACTIVE", "joined_on": None, "left_on": None}, {"din": "00000082", "name": "OLD SAMPLE", "status": "RETIRED", "joined_on": "2021-06-01", "left_on": None}]}


def both(monkeypatch, fails=None):
    """Verizol, and data.gov.in behind it."""
    asked = []

    def get(url, params, headers, timeout):
        asked.append(url)
        if not url.startswith(mca.VERIZOL):
            return httpx.Response(200, json=open_data(params))
        if isinstance(fails, Exception):
            raise fails
        no = url.rsplit("/", 1)[1]
        code = 401 if headers["Authorization"] != f"Bearer {VZ}" else 400 if no == "X" else fails or (200 if no in (CIN, "AAA-1234") else 404)
        return httpx.Response(code, json={"data": LLP if "/llps/" in url else FIRM, "meta": {"credits_remaining": 97}} if code == 200 else {"code": "x"})
    monkeypatch.setattr(mca.httpx, "get", get)
    return asked


def test_verizol_is_read(monkeypatch):
    both(monkeypatch)
    f = mca.verizol(VZ, CIN)
    assert (f["name"], f["type"], f["roc"], f["status"], f["listed"], f["email"], f["authorised"], f["as_on"], f["left"]) == ("SAMPLE MILLS PRIVATE LIMITED", "private_company", "Bangalore", "Struck off", "Unlisted", "", "1000000.00", "2026-12-20", 97)
    assert f["office"] == "1 Sample Street, Jayanagar, Bengaluru, Karnataka, 560011" and [(d["din"], d["post"], d["from"], d["to"]) for d in f["directors"]] == [("00000091", "Director", "2021-06-01", ""), ("00000092", "", "2022-07-15", "")]
    f = mca.verizol(VZ, "AAA-1234")
    assert (f["type"], f["name"], f["more"]) == ("llp", "SAMPLE LLP", 2) and [(d["din"], d["name"], d["from"]) for d in f["directors"]] == [("00000081", "TARA SAMPLE", "2021-06-01"), ("", "SAMPLE HOLDINGS LIMITED", "")]
    for fails, word in ((httpx.ReadTimeout("x"), "did not answer"), (401, "does not accept"), (402, "used up"), (403, "paused"), (404, "does not have"), (429, "too many"), (500, "could not give")):
        both(monkeypatch, fails)
        with pytest.raises(mca.Bad, match=word):
            mca.verizol(VZ, CIN)
    answer(monkeypatch, {"data": {**FIRM, "cin": "U1"}})
    with pytest.raises(mca.Bad, match="could not give"):
        mca.verizol(VZ, CIN)


def test_one_fetch_brings_the_directors(c, w, monkeypatch):  # noqa: F811
    asked, h = both(monkeypatch), w["admin"]
    at = f"/api/roc/clients/{ok(c.post('/api/admin/clients', headers=h, json={'name': 'Sample Mills Private Limited'}))['id']}"
    assert c.put("/api/roc/mca/key/verizol", headers=w["make"], json={"key": VZ}).status_code == 403 and c.put("/api/roc/mca/key/other", headers=h, json={"key": VZ}).status_code == 422
    for bad in (KEY, VZ + "9"):
        assert c.put("/api/roc/mca/key/verizol", headers=h, json={"key": bad}).status_code == 400
    assert ok(c.put("/api/roc/mca/key/verizol", headers=h, json={"key": VZ}))["said"] == "" and asked == [f"{mca.VERIZOL}/companies/X"] * 2  # a key is tried free of cost
    got = c.get("/api/roc/mca/key", headers=w["make"])
    assert got.json()["verizol"]["set"] and not got.json()["data_gov"]["set"] and VZ not in got.text
    d = ok(c.post(at + "/mca/fetch", headers=h, json={"no": CIN}))
    assert [(x["name"], x["state"], x["tick"], bool(x["why"])) for x in d["found"]["directors"]] == [("ASHA SAMPLE", "new", True, False), ("KIRAN SAMPLE", "new", True, True)] and d["found"]["charges"] is None and d["found"]["left"] == 97
    x = d["found"]["directors"][0]
    body = {"name": d["found"]["name"], "details": {r["key"]: r["value"] for r in d["rows"]}, "facts": {k: v for k, v in d["found"].items() if isinstance(v, str)}, "directors": [{k: x[k] or None for k in ("from", "to")} | {k: x[k] for k in ("name", "din", "post")}]}
    assert ok(c.post(at + "/mca/take", headers=h, json=body)) == {"started": True, "details": 5, "people": 1, "drafts": 0, "recorded": 1}
    now = c.get(at, headers=h).json()
    assert [x["post"] for x in now["directors"]] == ["Director"] and now["mca"]["source"] == "Verizol" and now["events"][0]["source"] == "mca"  # the one who fetched may approve: no second step
    assert d["capital"] == {"amount": "1000000.00", "on": "2021-06-01"}  # the amount is MCA's, the class and face value are said by the person
    cap = {"amount": "1000000.00", "cls": "Equity", "face": "10", "on": "2021-06-01"}
    assert c.post(at + "/mca/take", headers=h, json={"capital": {**cap, "face": "7"}}).status_code == 400
    assert ok(c.post(at + "/mca/take", headers=h, json={"capital": cap}))["recorded"] == 1
    k = c.get(at, headers=h).json()["classes"][0]
    assert (k["cls"], float(k["face"]), k["shares"]) == ("Equity", 10, 100000) and c.post(at + "/mca/take", headers=h, json={"capital": cap}).status_code == 409
    assert ok(c.post(at + "/mca/fetch", headers=h, json={"no": CIN}))["capital"] is None
    x = d["found"]["directors"][1]  # the designation that was missing is typed on the screen
    assert "No designation" in x["why"]
    row = {"name": x["name"], "din": x["din"], "from": x["from"]}
    assert c.post(at + "/mca/take", headers=h, json={"name": d["found"]["name"], "directors": [row]}).status_code == 400
    assert ok(c.post(at + "/mca/take", headers=h, json={"name": d["found"]["name"], "directors": [{**row, "post": "Director"}]}))["recorded"] == 1
    monkeypatch.setitem(FIRM, "directors", [{"din": "00000094", "name": "EARLY SAMPLE", "designation": "Director", "appointment_date": "2015-01-01"}])
    assert "01-01-2015, before the incorporation" in ok(c.post(at + "/mca/fetch", headers=h, json={"no": CIN}))["found"]["directors"][0]["why"]
    both(monkeypatch, 402)  # no lookups left: said plainly, or the free data in its place
    r = c.post(at + "/mca/fetch", headers=h, json={"no": CIN})
    assert r.status_code == 400 and "used up" in r.json()["detail"]
    ok(c.put("/api/roc/mca/key/data_gov", headers=h, json={"key": KEY}))
    d = ok(c.post(at + "/mca/fetch", headers=h, json={"no": CIN}))
    assert d["found"]["source"] == "data.gov.in" and d["found"]["directors"] is None and "used up" in d["notes"][0] and "no directors here" in d["notes"][0]
    both(monkeypatch)  # both answer: details of the open data, directors of Verizol
    d = ok(c.post(at + "/mca/fetch", headers=h, json={"no": CIN}))
    assert d["found"]["source"] == "data.gov.in" and d["found"]["office"].startswith("1 SAMPLE STREET") and d["found"]["status"] == "Active" and len(d["found"]["directors"]) == 1 and d["found"]["left"] == 97
    monkeypatch.setitem(FIRM, "last_updated", "2021-06-01T00:00:00Z")
    assert any("copy of this number is of 01-06-2021. Directors" in n for n in ok(c.post(at + "/mca/fetch", headers=h, json={"no": CIN}))["notes"])
    monkeypatch.setitem(FIRM, "directors", [])
    d = ok(c.post(at + "/mca/fetch", headers=h, json={"no": CIN}))
    assert d["found"]["directors"] == [] and any("has no directors" in n and "01-06-2021" in n for n in d["notes"])
    both(monkeypatch, 402)
    r = c.post(at + "/mca/fetch", headers=h, json={"no": CIN.replace("77", "78")})
    assert r.status_code == 400 and "used up" in r.json()["detail"] and "not in the open data" in r.json()["detail"]
    for site in ("verizol", "data_gov"):
        ok(c.delete(f"/api/roc/mca/key/{site}", headers=h))


def test_old_registers_can_still_come_after_a_fetch(c, w):  # noqa: F811
    """Directors that MCA's data gave stay when the sheet has none, and make way for those of the sheet."""
    h = w["admin"]
    at = f"/api/roc/clients/{ok(c.post('/api/admin/clients', headers=h, json={'name': 'Sheet Mills Private Limited'}))['id']}"
    ok(c.put(at, headers=h, json={"type": "private_company", "small": True, "cin": CIN.replace("77", "55"), "incorporated": "2021-06-01", "roc": "Bengaluru", "office": "1 Sample Street, Bengaluru"}))
    when = date.today().isoformat()
    ok(c.post(at + "/mca/take", headers=h, json={"name": "", "capital": {"amount": "500000", "cls": "Equity", "face": "10", "on": "2021-06-01"}, "directors": [{"name": "ASHA SAMPLE", "din": "00000091", "post": "Director", "from": when}]}))
    now = c.get(at, headers=h).json()
    assert len(now["directors"]) == 1 and not any("DIR-12" in x["form"] for x in now["dues"])  # MCA has it already

    def sheet(directors, capital=True):
        rows = {"People": [{"name": "ASHA SAMPLE"}], "Share capital": [{"on": date(2021, 6, 1), "cls": "Equity", "face": 10, "shares": 1000}] if capital else [], "Directors": directors}
        wb = load_workbook(io.BytesIO(sh.template()))
        for name, lines in rows.items():
            for n, line in enumerate(lines, 2):
                for i, (k, _) in enumerate(sh.SHEETS[name], 1):
                    wb[name].cell(n, i).value = line.get(k)
        f = io.BytesIO()
        wb.save(f)
        return ok(c.post(at + "/upload", headers=h, files={"file": ("r.xlsx", f.getvalue())}))
    sheet([{"who": "ASHA SAMPLE", "post": "Director", "on": date(2021, 6, 1)}], capital=False)
    assert [x["shares"] for x in c.get(at, headers=h).json()["classes"]] == [50000]  # nothing of capital in the sheet: MCA's stays
    assert sheet([])["entries"] == 1 and [x["shares"] for x in c.get(at, headers=h).json()["classes"]] == [1000]  # the capital is the sheet's
    sheet([{"who": "ASHA SAMPLE", "post": "Managing Director", "on": date(2021, 6, 1)}])
    now = c.get(at, headers=h).json()
    assert [(x["post"], x["from"]) for x in now["directors"]] == [("Managing Director", "2021-06-01")] and len(now["events"]) == 2
