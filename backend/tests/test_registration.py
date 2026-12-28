"""GST registrations: the list that follows from the answers, the checks, the letters, the client's side, the OTP, and the tracker."""

import io
import time
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.core.db import db_session
from app.main import app
from app.models import AuditEvent, Registration
from app.registration import check, fit, form, letters, rules, service
from test_drafting import make_pdf
from test_portal import _add, _h, _join, _staff

PEOPLE = [dict(id="p1", name="Anil Sample", father="Mohan Sample", dob="1980-05-04", gender="Male", signs=True, pan="ABCPS1234K", mobile="9845012345", email="anil@sample.example", address="7, Park Road, Bengaluru 560001"),
          dict(id="p2", name="Sunita Sample", father="Hari Rao", dob="1984-01-09", gender="Female", pan="ABCPR9876L", mobile="9845012346", email="sunita@sample.example", address="7, Park Road, Bengaluru 560001")]
ANSWERS = dict(reg_type="regular", entity="partnership", premises="consent", legal_name="Sample Associates", trade_name="Sample Associates", pan="AAAFS1234C", email="accounts@sample.example",
               mobile="90000 00000", state="Karnataka", address=dict(unit="No. 12", floor="1st Floor", road="3rd Main", locality="Sample Nagar", city="Bengaluru", district="Bengaluru Urban", pin="560001"),
               start_on="2026-12-01", reason="Crossing the threshold", activity=["Wholesale Business"], goods=[dict(code="8544", name="Insulated wire and cable")],
               owner_name="Ramesh Sample", owner_father="Mohan Sample", owner_address="No. 12, Ground Floor, 3rd Main, Bengaluru 560001", owner_relation="Brother of a partner",
               portion="The entire first floor", area="600", people=PEOPLE)


def full(**kw):
    return form.clean(form.DetailsIn(**{**ANSWERS, **kw}))


def keys(d, on=date(2027, 1, 1), items=None):
    return [w["key"] for w in rules.wanted(items or rules.DEFAULTS, d, on)]


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as cl:
        yield cl


@pytest.fixture(scope="module")
def admin(c):
    return _staff(c, "admin@sreshta.local")


@pytest.fixture(scope="module")
def staff(c):
    return _staff(c, "staff@sreshta.local")


@pytest.fixture(scope="module")
def co(c, admin):
    return c.post("/api/admin/clients", headers=admin, json={"name": "Sample Associates", "pan": "AAAFS1234C"}).json()["id"]


@pytest.fixture(scope="module")
def owner(c, admin, co):
    return _join(c, _add(c, admin, co, "owner@regsample.example.com", "admin")["invite_key"], mfa=True)[0]


@pytest.fixture(scope="module")
def clerk(c, admin, co):
    return _join(c, _add(c, admin, co, "clerk@regsample.example.com", "staff")["invite_key"])[0]


@pytest.fixture(scope="module")
def key(c, admin):
    return _h(c.post("/api/admin/tracker/key", headers=admin).json()["key"])


def get(c, h, rid):
    r = c.get(f"/api/registrations/{rid}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def item(c, h, rid, k):
    return next(i for i in get(c, h, rid)["items"] if i["key"] == k)


def settled(c, h, rid):
    for _ in range(200):
        x = get(c, h, rid)
        if not any(f["state"] == "reading" for i in x["items"] for f in i["files"]):
            return x
        time.sleep(0.05)
    raise AssertionError("still reading")


def photo(text="", size=(600, 800), color=(180, 90, 60)):
    im = Image.new("RGB", size, color)
    if text:
        ImageDraw.Draw(im).text((20, 40), text, fill="white", font_size=40)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=95)
    return b.getvalue()


BILL = ["Electricity bill", "Name: RAMESH SAMPLE", "No 12, 1st Floor, 3rd Main, Sample Nagar", "Bengaluru 560001", f"Bill date {(date.today() - timedelta(days=20)):%d-%m-%Y}"]


# ---- the list -------------------------------------------------------------------------------------------------------
def test_the_list_follows_entity_premises_and_signatory():
    k = keys(full())
    assert {"pan", "deed", "photo:p1", "photo:p2", "aadhaar:p1", "owner_proof", "noc", "authority", "bank"} <= set(k)
    assert not {"agreement", "own_proof", "coi", "resolution", "aadhaar:p2"} & set(k)
    assert "agreement" in (r := keys(full(premises="rented", agreement="registered"))) and not {"landlord_proof", "noc", "undertaking"} & set(r)
    assert {"agreement", "landlord_proof"} <= set(keys(full(premises="rented", agreement="unregistered")))
    assert {"undertaking", "tenant_bill"} <= set(r := keys(full(premises="rented", agreement="none"))) and "agreement" not in r
    assert {"coi", "resolution"} <= set(r := keys(full(entity="company", premises="owned"))) and not {"authority", "deed", "noc"} & set(r)
    assert {"desk", "provider_proof"} <= set(keys(full(premises="cowork")))
    one = full(entity="proprietor", people=[PEOPLE[0]])
    assert not {"pan", "authority", "authority_other"} & set(keys(one))
    other = full(entity="proprietor", people=[{**PEOPLE[0], "signs": False}, {**PEOPLE[1], "member": False, "signs": True}])
    assert {"authority_other", "aadhaar:p2"} <= set(keys(other))


def test_every_case_has_a_list_with_its_premises_and_signature():
    for e in form.ENTITIES:
        for p in form.PLACES:
            prem, _, ag = p.partition("_")
            k = keys(full(entity=e, premises=prem, agreement=ag))
            assert any(x.startswith("photo:") for x in k), (e, p)
            assert {"own_proof", "agreement", "undertaking", "noc", "desk", "heir_affidavit", "sez"} & set(k), (e, p)
            assert e in ("proprietor", "huf") or {"authority", "resolution"} & set(k), (e, p)


def test_a_rule_starts_and_ends_on_its_day():
    new = rules.RuleIn(key="geo", name="Photo of the shop", start=date(2027, 4, 1), end=date(2027, 6, 30)).model_dump(mode="json")
    for on, there in ((date(2027, 3, 31), False), (date(2027, 4, 1), True), (date(2027, 6, 30), True), (date(2027, 7, 1), False)):
        assert ("geo" in keys(full(), on, [*rules.DEFAULTS, new])) is there


def test_open_answers_are_named():
    assert form.gaps(full()) == []
    assert "Owner's address" in form.gaps(full(owner_address=""))
    assert form.gaps(full(pan="AAAF1234")) == ["PAN of the business is not in the right form"]
    assert {"DIN of Anil Sample", "Company number (CIN)"} <= set(form.gaps(full(entity="company")))
    assert form.gaps(full(people=[]))[0] == "Name of the partner"
    assert form.core_gaps(form.blank())


def test_the_sheet_is_in_the_portals_order():
    s = form.sheet(full())
    assert [p["title"] for p in s] == ["Part A: start", "Business details", "Partner: Anil Sample, signs the application", "Partner: Sunita Sample", "Principal place of business", "Goods and services"]
    assert {"label": "Nature of possession", "value": "Consent"} in s[4]["rows"]


# ---- what the app finds ---------------------------------------------------------------------------------------------
class I:
    def __init__(self, look=(), photo=False, person=None):
        self.look, self.photo, self.person = list(look), photo, person


def test_a_bill_is_compared_with_the_answers():
    look = I(["owner_name", "address", "date"])
    r = check.check(look, full(), "bill.pdf", make_pdf(BILL), date.today())
    assert r["say"] == "ok" and "560001" in r["address"], r
    r = check.check(look, full(), "bill.pdf", make_pdf([x.replace("3rd Main", "2nd Main") for x in BILL]), date.today())
    assert r["say"] == "look" and any("3rd Main" in x["text"] for x in r["lines"]), r
    r = check.check(look, full(), "bill.pdf", make_pdf([*BILL[:-1], "Bill date 01-02-2026"]), date(2026, 12, 27))
    assert any("01-02-2026" in x["text"] and x["ok"] is False for x in r["lines"])
    r = check.check(look, full(owner_name="Suresh Kumar"), "bill.pdf", make_pdf(BILL), date.today())
    assert r["lines"][0]["ok"] is False


def test_the_pan_on_the_card_is_compared():
    card = make_pdf(["INCOME TAX DEPARTMENT", "ANIL SAMPLE", "Permanent Account Number", "ABCPS1234K", "Signature of the holder here"])
    r = check.check(I(["person_name", "person_pan"], person="p1"), full(), "pan.pdf", card, date.today())
    assert r["say"] == "ok"
    bad = full(people=[{**PEOPLE[0], "pan": "ABCPS1235K"}, PEOPLE[1]])
    r = check.check(I(["person_pan"], person="p1"), bad, "pan.pdf", card, date.today())
    assert r["say"] == "look" and "ABCPS1234K" in r["lines"][0]["text"]


def test_a_photo_is_looked_at():
    p = I(photo=True)
    assert check.check(p, full(), "a.jpg", photo(), date.today())["say"] == "ok"
    assert check.check(p, full(), "a.jpg", photo(size=(900, 500)), date.today())["say"] == "look"
    assert check.check(p, full(), "a.jpg", photo(color=(120, 120, 120)), date.today())["say"] == "look"
    assert check.check(p, full(), "a.pdf", make_pdf(["x"]), date.today())["say"] == "look"


def test_files_are_made_to_fit_the_portal():
    import os

    noisy = Image.frombytes("RGB", (1400, 1900), os.urandom(1400 * 1900 * 3))
    b = io.BytesIO()
    noisy.save(b, "JPEG", quality=95)
    name, data, fits = fit.ready("Photo of A/B", True, [("x.jpg", b.getvalue())])
    assert name == "Photo of A B.jpg" and fits and len(data) <= 100 * 1024
    name, data, fits = fit.ready("Deed", False, [("1.jpg", b.getvalue()), ("2.jpg", b.getvalue()), ("3.pdf", make_pdf(["page three"]))])
    from pypdf import PdfReader

    assert name == "Deed.pdf" and fits and len(data) <= 1000 * 1024 and len(PdfReader(io.BytesIO(data)).pages) == 3
    name, data, fits = fit.ready("Small", False, [("3.pdf", make_pdf(["page three"]))])
    assert fits and "page three" in PdfReader(io.BytesIO(data)).pages[0].extract_text()  # not turned into a picture


def test_the_letters_are_filled_and_name_what_is_open():
    html, lost = letters.fill(letters.NOC, full(), date(2027, 1, 2))
    assert lost == [] and all(x in html for x in ("02-01-2027", "Ramesh Sample", "Mohan Sample", "M/s Sample Associates", "600", "560001", "Brother of a partner"))
    html, lost = letters.fill(letters.NOC, full(area="", owner_name="A & <b>B</b>"), date(2027, 1, 2))
    assert lost == ["Area in square feet"] and "&lt;b&gt;" in html
    html, lost = letters.fill(letters.UNDERTAKING, full(premises="rented", agreement="none", since="April 2024"), date(2027, 1, 2))
    assert lost == [] and "aged 46 years" in html and "April 2024" in html


# ---- the whole way --------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def rid(c, admin, co, owner):
    r = c.post("/api/registrations", headers=admin, json={"client_id": co, "needed_by": "2027-01-10"})
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    x = get(c, admin, rid)
    assert (x["stage"], x["details"]["legal_name"], x["items"]) == ("details", "Sample Associates", [])
    return rid


def test_the_client_answers_and_staff_confirm(c, admin, rid, owner, clerk, co):
    at = f"/api/portal/registrations/{rid}"
    assert c.get(at, headers=owner).json()["questions"] is None
    assert c.put(f"{at}/answers", headers=owner, json={"details": ANSWERS, "rev": 0}).status_code == 409
    s = c.post(f"/api/registrations/{rid}/send", headers=admin, json={"what": "questions", "how": "email"}).json()
    assert "questions" in s["text"]
    assert c.get(at, headers=clerk).status_code == 404  # the owners' papers are for the company's admin
    assert c.get(f"/api/portal/companies/{co}/home", headers=clerk).json()["registrations"] == []
    assert c.get(f"/api/portal/companies/{co}/home", headers=owner).json()["registrations"][0]["todo"] == 1
    assert c.put(f"{at}/answers", headers=owner, json={"details": {**ANSWERS, "people": []}, "rev": 0, "done": True}).status_code == 400
    assert c.put(f"{at}/answers", headers=owner, json={"details": ANSWERS, "rev": 0, "done": True}).json() == {"rev": 1}
    x = get(c, admin, rid)
    assert x["next"] == "Check the client's answers" and x["gaps"] == []
    assert c.put(f"/api/registrations/{rid}/details", headers=admin, json={"details": x["details"], "rev": 0, "confirm": True}).status_code == 409
    r = c.put(f"/api/registrations/{rid}/details", headers=admin, json={"details": x["details"], "rev": 1, "confirm": True, "needed_by": "2027-01-10"})
    assert r.status_code == 200, r.text
    x = get(c, admin, rid)
    assert x["stage"] == "documents" and x["confirmed"] and not x["open_to_client"] and x["changed"] is None
    assert c.put(f"{at}/answers", headers=owner, json={"details": ANSWERS, "rev": 2}).status_code == 409


def test_the_list_goes_out_and_the_client_sends(c, admin, rid, owner):
    at = f"/api/portal/registrations/{rid}"
    assert c.get(at, headers=owner).json()["items"] == []  # until it is sent
    s = c.post(f"/api/registrations/{rid}/send", headers=admin, json={"what": "list", "how": "whatsapp"}).json()
    assert "Partnership deed" in s["text"] and "Photo of Anil Sample" in s["text"] and "NOC" not in s["text"]
    seen = c.get(at, headers=owner).json()["items"]
    assert not any(i["paper"] for i in seen)
    r = c.get(f"/api/registrations/{rid}/checklist.pdf", headers=admin)
    assert r.content.startswith(b"%PDF")
    bill = next(i for i in seen if "Ownership paper" in i["name"])
    r = c.post(f"/api/portal/registration-items/{bill['id']}/files", headers=owner, files=[("files", ("bill.pdf", make_pdf([x.replace("3rd Main", "2nd Main") for x in BILL])))])
    assert r.status_code == 200 and r.json() == {"added": 1}, r.text
    settled(c, admin, rid)
    i = item(c, admin, rid, "owner_proof")
    assert i["status"] == "check" and i["files"][0]["found"]["say"] == "look" and i["files"][0]["from_client"]
    assert "found" not in str(c.get(at, headers=owner).json())  # what the app thinks is for the staff
    assert c.post(f"/api/registrations/items/{i['id']}/again", headers=admin, json={"reply": "The bill says 2nd Main. Send the right one."}).status_code == 200
    mine = next(x for x in c.get(at, headers=owner).json()["items"] if x["id"] == i["id"])
    assert mine["status"] == "again" and "2nd Main" in mine["reply"]
    assert c.post(f"/api/portal/registration-items/{i['id']}/files", headers=owner, files=[("files", ("bill2.pdf", make_pdf(BILL)))]).status_code == 200
    settled(c, admin, rid)
    i = item(c, admin, rid, "owner_proof")
    assert [f["filename"] for f in i["files"]] == ["bill2.pdf"] and i["files"][0]["found"]["say"] == "ok"
    assert i["status"] == "check"  # the app never ticks by itself
    assert c.post(f"/api/registrations/items/{i['id']}/ok", headers=admin, json={}).status_code == 200
    assert c.post(f"/api/portal/registration-items/{i['id']}/files", headers=owner, files=[("files", ("b.pdf", make_pdf(["x"])))]).status_code == 409


def test_an_aadhaar_opens_only_for_those_who_handle_it(c, admin, staff, rid, co):
    i = item(c, admin, rid, "aadhaar:p1")
    assert c.post(f"/api/registrations/items/{i['id']}/files", headers=admin, files=[("files", ("a.pdf", make_pdf(["ANIL SAMPLE", "Government of India", "1234 5678 9012"])))]).status_code == 200
    x = settled(c, admin, rid)
    i = next(i for i in x["items"] if i["key"] == "aadhaar:p1")
    assert "1234" not in str(i["files"][0]["found"])
    uid = next(u for u in c.get("/api/admin/users", headers=admin).json() if u["email"] == "staff@sreshta.local")["id"]
    assert c.put(f"/api/admin/users/{uid}/grants", headers=admin, json={"client_id": co, "permissions": ["compliance:view", "compliance:prepare"]}).status_code == 200
    assert get(c, staff, rid)["can_edit"]
    f = f"/api/registrations/files/{i['files'][0]['id']}"
    assert c.get(f, headers=staff).status_code == 403 and c.get(f, headers=admin).status_code == 200
    assert c.put(f"/api/registrations/{rid}/handler", headers=admin, json={"user_id": uid}).status_code == 200
    assert c.get(f, headers=staff).status_code == 200


def test_the_letters_go_to_the_client_and_come_back_signed(c, admin, rid, owner):
    noc = item(c, admin, rid, "noc")
    assert "Ramesh Sample" in noc["letter"]["html"] and noc["letter"]["lost"] == []
    for k, sign in (("docx", b"PK"), ("pdf", b"%PDF")):
        assert c.get(f"/api/registrations/items/{noc['id']}/letter.{k}", headers=admin).content.startswith(sign)
    assert c.get(f"/api/portal/registration-items/{noc['id']}/letter.pdf", headers=owner).status_code == 404  # not sent yet
    assert c.post(f"/api/registrations/{rid}/send", headers=admin, json={"what": "letter", "how": "login", "item_id": noc["id"]}).status_code == 200
    assert c.get(f"/api/portal/registration-items/{noc['id']}/letter.pdf", headers=owner).content.startswith(b"%PDF")
    assert c.post(f"/api/portal/registration-items/{noc['id']}/files", headers=owner, files=[("files", ("noc.pdf", c.get(f"/api/registrations/items/{noc['id']}/letter.pdf", headers=admin).content))]).status_code == 200
    settled(c, admin, rid)
    assert c.post(f"/api/registrations/items/{noc['id']}/ok", headers=admin, json={"seen": ["names"]}).status_code == 400
    assert c.post(f"/api/registrations/items/{noc['id']}/ok", headers=admin, json={"seen": ["names", "all", "clear"]}).status_code == 200


def test_the_authorisation_is_written_under_drafting(c, admin, rid):
    a = item(c, admin, rid, "authority")
    assert a["letter"] is None
    assert c.post(f"/api/registrations/{rid}/send", headers=admin, json={"what": "letter", "how": "login", "item_id": a["id"]}).status_code == 409
    did = c.post(f"/api/registrations/items/{a['id']}/draft", headers=admin).json()["id"]
    assert c.post(f"/api/registrations/items/{a['id']}/draft", headers=admin).json()["id"] == did
    d = c.get(f"/api/drafting/drafts/{did}", headers=admin).json()
    assert d["kind"] == "authority" and d["registration"] == rid and d["notice"] is None and "GST registration of" in d["title"]
    p = c.get(f"/api/drafting/drafts/{did}/pack", headers=admin).json()
    out = p["instructions"] + p["papers"]
    for secret in ("Sample", "SAMPLE", "Anil", "Sunita", "3rd Main", "560001"):
        assert secret not in out, (secret, out)
    codes = {x["value"]: x["code"] for x in p["codes"]}
    text = f"## Document\n\nAUTHORISATION LETTER\n\nWe, the partners of [CLIENT], authorise {codes['Anil Sample']} to apply for registration under GST.\n\n____ {codes['Sunita Sample']}\n\n## Sections and judgments\n\nNone"
    assert c.post(f"/api/drafting/drafts/{did}/answer", headers=admin, json={"text": text}).status_code == 200
    d = c.get(f"/api/drafting/drafts/{did}", headers=admin).json()
    assert "Sample Associates" in d["body"] and "Anil Sample" in d["body"] and d["gaps"] == [] and d["checks"] == []
    assert item(c, admin, rid, "authority")["letter"] is None  # not before it is approved
    r = c.post(f"/api/drafting/drafts/{did}/approve", headers=admin, json={"rev": d["rev"]})
    assert r.status_code == 200, r.text
    assert "Anil Sample" in item(c, admin, rid, "authority")["letter"]["html"]
    assert "Reply to" not in c.get(f"/api/drafting/drafts/{did}/word", headers=admin).headers["content-disposition"]


def _finish(c, admin, rid):
    for i in get(c, admin, rid)["items"]:
        if i["status"] == "ok" or not i["must"]:
            continue
        name, data = ("x.jpg", photo(size=(600 + i["id"], 900))) if i["photo"] else ("x.pdf", make_pdf([f"Paper {i['id']} Sample Associates"]))
        if not i["files"]:
            assert c.post(f"/api/registrations/items/{i['id']}/files", headers=admin, files=[("files", (name, data))]).status_code == 200
        settled(c, admin, rid)
        assert c.post(f"/api/registrations/items/{i['id']}/ok", headers=admin, json={"seen": ["names", "all", "clear"]}).status_code == 200


def test_register_opens_when_all_is_ticked_and_the_files_are_ready(c, admin, rid):
    assert get(c, admin, rid)["stage"] == "documents"
    _finish(c, admin, rid)
    x = get(c, admin, rid)
    assert x["stage"] == "ready" and x["ready"] == x["needed"]
    up = c.get(f"/api/registrations/{rid}/uploads", headers=admin).json()
    assert all(u["problem"] is None for u in up) and "Photo of Anil Sample.jpg" in [u["name"] for u in up] and not any("Aadhaar" in u["name"] or "PAN" in u["name"] for u in up)
    assert c.get(f"/api/registrations/{rid}/uploads.zip", headers=admin).content.startswith(b"PK")


def test_the_otp_passes_through_and_is_gone(c, admin, rid, owner, clerk):
    at = f"/api/portal/registrations/{rid}/otp"
    assert c.post(at, headers=owner, json={"mobile": "482913"}).status_code == 409
    assert c.post(f"/api/registrations/{rid}/otp", headers=admin, json={"wanted": "both"}).status_code == 200
    assert c.post(at, headers=clerk, json={"mobile": "482913"}).status_code == 404
    assert c.post(at, headers=owner, json={"mobile": "48 29 13"}).status_code == 200
    assert "482913" not in c.get(f"/api/portal/registrations/{rid}", headers=owner).text
    o = get(c, admin, rid)["otp"]
    assert (o["mobile"], o["email"]) == ("482913", None)
    with db_session(None, platform_admin=True) as db:
        r = db.get(Registration, rid)
        assert "482913" not in (r.otp_mobile or "")
        assert not any("482913" in str(e.after) for e in db.query(AuditEvent).filter(AuditEvent.entity_type == "registration"))
        r.otp_until = r.otp_until - timedelta(minutes=11)
    assert get(c, admin, rid)["otp"] is None
    with db_session(None) as db:
        service.otp_sweep(db)
    with db_session(None, platform_admin=True) as db:
        assert db.get(Registration, rid).otp_mobile is None


def test_after_filing(c, admin, rid, owner, co):
    p = f"/api/registrations/{rid}/portal"
    assert c.put(p, headers=admin, json={"trn": "12"}).status_code == 400
    assert c.put(p, headers=admin, json={"trn": "292600012345TRN"}).status_code == 200
    x = get(c, admin, rid)
    assert x["trn_until"] == str(date.fromisoformat(x["trn_on"]) + timedelta(days=15))
    assert c.put(p, headers=admin, json={"arn": "AA2912260001234"}).status_code == 200
    assert get(c, admin, rid)["stage"] == "applied"
    assert c.put(f"/api/registrations/{rid}/details", headers=admin, json={"details": ANSWERS, "rev": x["rev"]}).status_code == 409
    q = get(c, admin, rid)["arn_on"]
    assert c.put(p, headers=admin, json={"query_on": q, "query_note": "Clearer bill"}).status_code == 200
    x = get(c, admin, rid)
    assert x["stage"] == "query" and x["reply_by"] == str(service.working_days(date.fromisoformat(q), 7))
    assert c.put(p, headers=admin, json={"replied_on": q}).status_code == 200
    assert get(c, admin, rid)["stage"] == "applied"
    assert c.put(p, headers=admin, json={"gstin": "29ZZZZZ1234F1Z5"}).status_code == 400  # another PAN
    assert "saved on the client" in c.put(p, headers=admin, json={"gstin": "29AAAFS1234C1Z5"}).json()["note"]
    x = get(c, admin, rid)
    assert x["stage"] == "done" and x["next"].startswith("Add bank details by")
    assert c.post(f"/api/registrations/{rid}/certificate", headers=admin, files=[("files", ("REG-06.pdf", make_pdf(["Form GST REG-06"])))]).status_code == 200
    home = c.get(f"/api/portal/companies/{co}/home", headers=owner).json()
    assert any(d["category"] == "GST" for d in home["folder"]) and home["registrations"][0]["gstin"] == "29AAAFS1234C1Z5"


def test_working_days():
    assert service.working_days(date(2026, 12, 25), 7) == date(2027, 1, 5)


def test_new_rules_reach_a_registration_only_by_a_person(c, admin, staff, co):
    rid = c.post("/api/registrations", headers=admin, json={"client_id": co}).json()["id"]
    assert c.put(f"/api/registrations/{rid}/details", headers=admin, json={"details": ANSWERS, "rev": 0, "confirm": True}).status_code == 200
    assert c.get("/api/registrations/rules", headers=staff).status_code == 403
    x = c.get("/api/registrations/rules", headers=admin).json()
    assert not x["own"] and x["basis"] == rules.BASIS
    new = [i for i in x["items"] if i["key"] != "deed"] + [{"key": "geo", "name": "Photo of the shop front", "places": ["consent"]}]
    body = {"items": new, "noc": x["noc"], "undertaking": x["undertaking"], "basis": "Circular 999", "rev": x["rev"]}
    assert c.put("/api/registrations/rules", headers=admin, json={**body, "noc": "I, {nobody}"}).status_code == 400
    assert c.put("/api/registrations/rules", headers=admin, json=body).status_code == 200
    assert c.put("/api/registrations/rules", headers=admin, json=body).status_code == 409
    d = get(c, admin, rid)
    assert d["changed"] == {"new": ["Photo of the shop front"], "gone": ["Partnership deed"], "other": []} and any(i["key"] == "deed" for i in d["items"])
    assert c.post(f"/api/registrations/{rid}/update-list", headers=admin).status_code == 200
    d = get(c, admin, rid)
    assert d["changed"] is None and "geo" in [i["key"] for i in d["items"]] and "deed" not in [i["key"] for i in d["items"]]
    assert c.post("/api/registrations/rules/checked", headers=admin).status_code == 200
    rev = c.get("/api/registrations/rules", headers=admin).json()["rev"]
    assert c.put("/api/registrations/rules", headers=admin, json={**body, "items": None, "rev": rev}).status_code == 200
    assert not c.get("/api/registrations/rules", headers=admin).json()["own"]
    assert c.post(f"/api/registrations/{rid}/close", headers=admin, json={"note": "Client gave up"}).status_code == 200


def test_a_changed_answer_keeps_what_has_come(c, admin, co):
    rid = c.post("/api/registrations", headers=admin, json={"client_id": co}).json()["id"]
    put = lambda d, rev: c.put(f"/api/registrations/{rid}/details", headers=admin, json={"details": d, "rev": rev, "confirm": True})  # noqa: E731
    assert put(ANSWERS, 0).status_code == 200
    i = item(c, admin, rid, "owner_proof")
    c.post(f"/api/registrations/items/{i['id']}/files", headers=admin, files=[("files", ("bill.pdf", make_pdf(BILL)))])
    assert put({**ANSWERS, "premises": "rented", "agreement": "registered"}, 1).status_code == 200
    x = settled(c, admin, rid)
    by = {i["key"]: i for i in x["items"]}
    assert by["owner_proof"]["off"] and "noc" not in by and "agreement" in by
    assert c.post(f"/api/registrations/{rid}/close", headers=admin, json={"note": "Test over"}).status_code == 200


# ---- the client starts it, and the tracker ---------------------------------------------------------------------------
def test_the_client_starts_one_and_the_tracker_takes_it(c, admin, owner, clerk, co, key):
    assert c.post(f"/api/portal/companies/{co}/registration", headers=clerk).status_code == 403
    rid = c.post(f"/api/portal/companies/{co}/registration", headers=owner).json()["id"]
    assert c.post(f"/api/portal/companies/{co}/registration", headers=owner).json()["id"] == rid
    row = next(x for x in c.get("/api/registrations", headers=admin).json() if x["id"] == rid)
    assert row["source"] == "client" and row["now"] == "Getting details"
    s = c.get("/api/tracker/state", headers=key).json()["registrations"]
    assert next(x for x in s["new"] if x["id"] == rid)["pan"] == "AAAFS1234C" and "Sample" not in str(s)
    put = lambda *regs, pan="AAAFS1234C": c.put("/api/tracker/registrations", headers=key, json={"clients": [{"id": 4001, "pan": pan, "registrations": list(regs)}]}).json()["here"]  # noqa: E731
    assert put({"id": 71, "status": "not_started", "expected": "2027-02-01", "handler": "Priya", "started_here": rid}) == {"71": rid}
    x = get(c, admin, rid)
    assert x["needed_by"] == "2027-02-01" and x["handler"] == "Priya"
    s = c.get("/api/tracker/state", headers=key).json()["registrations"]
    assert not any(x["id"] == rid for x in s["new"]) and next(x for x in s["known"] if x["tracker_id"] == 71)["stage"] == "details"
    got = put({"id": 71, "status": "wip"}, {"id": 72, "status": "not_started"}, {"id": 73, "status": "completed"})
    assert got["71"] == rid and got["72"] != rid and "73" not in got
    assert put({"id": 74, "status": "wip"}, pan="ZZZZZ0000Z") == {}
    assert c.get("/api/registrations/find?tracker=72", headers=admin).json()["id"] == got["72"]


def test_another_companys_people_see_nothing(c, admin, rid):
    other = c.post("/api/admin/clients", headers=admin, json={"name": "Reg Stranger"}).json()["id"]
    h = _join(c, _add(c, admin, other, "owner@stranger.example.com", "admin")["invite_key"], mfa=True)[0]
    i = item(c, admin, rid, "noc")
    for m, u in (("get", f"/api/portal/registrations/{rid}"), ("get", f"/api/portal/registration-items/{i['id']}/letter.pdf"), ("delete", f"/api/portal/registration-files/{i['files'][0]['id']}")):
        assert getattr(c, m)(u, headers=h).status_code in (403, 404)
