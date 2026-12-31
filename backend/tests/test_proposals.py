"""Proposals: what is put in, what the client sees and accepts, and what the tracker gets."""

import io
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from test_portal import _h, _staff

from app.core.config import get_settings
from app.core.db import set_tenant
from app.main import app
from app.portal.view import today
from app.proposals import content as ct

SETUP, URL, OPEN = "/api/proposal-setup", "/api/proposals", "/api/portal/proposal"
BANK = {"account_name": "Sample Firm", "account_no": "1234 5678 9012", "bank": "Sample Bank", "ifsc": "smpl0123456", "upi": "sample@bank", "upi_name": "Sample Firm"}
LISTS = {"services": [{"ref": "registration:1", "kind": "registration", "name": "GST Registration", "docs": ["PAN card of each promoter", "Certificate of incorporation", "Cancelled cheque"]},
                      {"ref": "registration:2", "kind": "registration", "name": "PF Registration", "docs": ["Cancelled cheque", "Aadhaar card of each director"]},
                      {"ref": "recurring:5", "kind": "recurring", "name": "Accounting", "frequency": "monthly"}],
         "clients": [{"id": 11, "name": "Sample Traders", "entity": "LLP", "contact": "Asha"}], "entity_types": ["LLP", "Private Limited Company"], "partners": [{"id": 1, "name": "Partner One"}], "staff": [{"id": 1, "name": "Partner One"}, {"id": 3, "name": "Staff One"}]}


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as cl:
        yield cl


@pytest.fixture(scope="module")
def admin(c):
    return _staff(c, "admin@sreshta.local")


@pytest.fixture(scope="module")
def key(c, admin):
    k = _h(c.post("/api/admin/tracker/key", headers=admin).json()["key"])
    ok(c.put("/api/tracker/lists", headers=k, json=LISTS))
    return k


@pytest.fixture(scope="module")
def firm(c, admin, key):
    """The first firm, with its bank details filled."""
    f = ok(c.get(f"{SETUP}/firms", headers=admin))[0]
    return ok(c.put(f"{SETUP}/firms/{f['id']}", headers=admin, json={**f, "bank": BANK}))


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def sql(q, **kw):
    with sessionmaker(create_engine(get_settings().database_admin_url)).begin() as db:
        set_tenant(db, None, True)
        r = db.execute(text(q), kw)
        return r.fetchall() if r.returns_rows else None


def draft(c, admin, firm, **data):
    """A proposal with the package and two services."""
    s = ok(c.get(SETUP, headers=admin))
    pid = ok(c.post(URL, headers=admin, json={"entity_id": firm["id"]}))["id"]
    p = ok(c.get(f"{URL}/{pid}", headers=admin))
    pack = {**s["packages"][0]["data"], "set_id": s["packages"][0]["id"]}
    for o, fee in zip(pack["options"], (10000, 20000, 40000)):
        o["fee"] = fee
    pack["extras"][0]["fee"] = 1500
    use = {x["ref"]: x for x in s["services"]}

    def service(ref, amount, **kw):
        x = use[ref]
        return {"ref": ref, "kind": x["kind"], "name": x["name"], "scope": x["setup"]["scope"], "fee": {**x["setup"]["fee"], "amount": amount}, "days": x["setup"]["days"], **kw}

    d = {**p["data"], "client": {"name": "Sample Foods", "contact": "Asha", "mobile": "98450 00000"}, "pack": pack,
         "services": [service("registration:1", 3000, waits="grp:a"), service("registration:2", 2000, waits="grp:a", optional=True), service("recurring:5", 8000, waits="grp:a")], **data}
    return save(c, admin, {**p, "data": d})


def save(c, admin, p):
    return ok(c.put(f"{URL}/{p['id']}", headers=admin, json={"rev": p["rev"], "data": p["data"]}))


def send(c, admin, p):
    s = ok(c.post(f"{URL}/{p['id']}/send", headers=admin))
    return s, s["link"].split("#")[1]


def test_only_a_super_admin(c, admin, key):
    staff = _staff(c, "staff@sreshta.local")
    n = 0
    for path, ops in app.openapi()["paths"].items():
        if path.startswith((SETUP, URL)):
            for m in ops:
                assert c.request(m, path.replace("{", "").replace("}", "").replace("pid", "1").replace("eid", "1"), headers=staff).status_code in (403, 422), path
                n += 1
            assert c.request(next(iter(ops)), path).status_code == 401
    assert n >= 20


def test_bank_details_are_locked_away_and_never_in_the_history(c, admin, firm):
    assert firm["bank"]["ifsc"] == "SMPL0123456" and firm["qr"].startswith("data:image/svg")
    seen = sql("SELECT bank_enc, details::text FROM proposal_entities")
    assert len(seen) == 2 and any(x[0] for x in seen) and all("5678" not in str(x) and "sample@bank" not in str(x) for x in seen)
    logged = str(sql("SELECT before::text, after::text FROM audit_events WHERE action LIKE 'proposal%'"))
    assert "account_no" in logged and "5678" not in logged and "sample@bank" not in logged
    for bad in ({"ifsc": "X"}, {"upi": "nobank"}, {"account_no": "12A"}):
        assert c.put(f"{SETUP}/firms/{firm['id']}", headers=admin, json={**firm, "bank": {**BANK, **bad}}).status_code == 422


def test_a_picture(c, admin, firm):
    b = io.BytesIO()
    Image.new("RGB", (50, 40), "red").save(b, "PNG")
    u = f"{SETUP}/firms/{firm['id']}/pictures/intro"
    assert ok(c.post(u, headers=admin, files={"file": ("a.png", b.getvalue())}))["has"]["intro"]
    assert c.get(u, headers=admin).headers["content-type"] == "image/jpeg"
    assert c.post(u, headers=admin, files={"file": ("a.png", b"no picture")}).status_code == 400
    assert not ok(c.delete(u, headers=admin))["has"]["intro"] and c.get(u, headers=admin).status_code == 404


def test_the_package_is_as_the_firm_wrote_it_and_can_be_changed(c, admin, key):
    p = ok(c.get(SETUP, headers=admin))["packages"][0]
    d = p["data"]
    count = {o["key"]: sum(o["key"] in x["on"] for g in d["groups"] for x in g["lines"]) for o in d["options"]}
    assert count == {"basic": 12, "standard": 22, "premium": 30}
    d["groups"][0]["lines"][0]["name"] = "First meeting"
    d["groups"][0]["lines"].pop()
    d["groups"][1]["lines"].append({"key": "new1", "name": "A line of ours", "on": ["premium"]})
    ok(c.put(f"{SETUP}/packages/{p['id']}", headers=admin, json=d))
    again = ok(c.get(SETUP, headers=admin))["packages"][0]["data"]
    assert again["groups"][0]["lines"][0]["name"] == "First meeting" and len(again["groups"][0]["lines"]) == 11 and again["groups"][1]["lines"][-1]["on"] == ["premium"]
    assert c.put(f"{SETUP}/packages/{p['id']}", headers=admin, json={**d, "options": []}).status_code == 422


def test_a_service_can_be_changed(c, admin, key):
    s = next(x for x in ok(c.get(SETUP, headers=admin))["services"] if x["ref"] == "registration:2")
    s["setup"]["scope"][0]["lines"] = ["Our own line"]
    ok(c.put(f"{SETUP}/services/registration:2", headers=admin, json=s["setup"]))
    assert next(x for x in ok(c.get(SETUP, headers=admin))["services"] if x["ref"] == "registration:2")["setup"]["scope"][0]["lines"] == ["Our own line"]
    assert c.put(f"{SETUP}/services/registration:99", headers=admin, json=s["setup"]).status_code == 404


def test_documents_are_asked_once_in_stages_and_stay_as_edited(c, admin, firm):
    p = draft(c, admin, firm)
    by = {x["name"]: x for x in p["data"]["docs"]}
    assert "PAN card of each promoter" not in by and set(by["PAN card of each director"]["need"]) == {"grp:a", "svc:registration:1"}
    assert set(by["Aadhaar of each director"]["need"]) == {"grp:a", "svc:registration:2"} and by["Aadhaar of each director"]["stage"] == "now"
    assert by["Certificate of incorporation"]["ours"] and by["Cancelled cheque"]["stage"] == "after:grp:a" and len(by["Cancelled cheque"]["need"]) == 2
    gone = by["Cancelled cheque"]["id"]
    p["data"]["docs"] = [x for x in p["data"]["docs"] if x["id"] != gone] + [{"id": "own1", "name": "A letter", "stage": "now", "own": True}]
    p["data"]["docs_off"] = [gone]
    p = save(c, admin, p)
    names = [x["name"] for x in p["data"]["docs"]]
    assert "Cancelled cheque" not in names and "A letter" in names
    p["data"]["services"] = p["data"]["services"][1:]
    assert "Certificate of incorporation" not in [x["name"] for x in save(c, admin, p)["data"]["docs"]]


def test_two_people_editing(c, admin, firm):
    p = draft(c, admin, firm)
    save(c, admin, p)
    assert c.put(f"{URL}/{p['id']}", headers=admin, json={"rev": p["rev"], "data": p["data"]}).status_code == 409


def test_from_sending_to_the_tracker(c, admin, key, firm):
    p = draft(c, admin, firm)
    assert p["missing"] == [] and p["number"].startswith("SBFA/")
    assert ok(c.get(f"{URL}/{p['id']}/pages", headers=admin))["pages"][0].startswith("data:image/jpeg")
    s, k = send(c, admin, p)
    assert "/proposal#" in s["link"] and s["link"] in s["text"] and k not in str(sql("SELECT key_hash, key_enc FROM proposals"))
    seen = ok(c.post(OPEN, json={"key": k}))
    assert [o["fee"] for o in seen["pack"]["options"]] == ["10000", "20000", "40000"] and seen["status"] == "opened" and seen["quote"]["choice"]["option"] == "standard"
    assert not {"rev", "tracker", "data"} & set(seen)
    choice = {"option": "basic", "extras": {"director": 2}, "services": ["registration:2"]}
    q = ok(c.post(f"{OPEN}/quote", json={"key": k, "choice": choice}))
    assert (q["totals"]["once"], q["totals"]["month"], q["totals"]["advance_total"]) == ("18000", "8000", "10620.00")
    assert q["pay"]["account_no"] == BANK["account_no"] and "am=10620.00" in q["pay"]["link"] and "pa=sample%40bank" in q["pay"]["link"].replace("@", "%40")
    assert c.post(f"{OPEN}/logo", json={"key": k}).headers["content-type"] == "image/png"

    # a new version while the client is reading
    p = ok(c.get(f"{URL}/{p['id']}", headers=admin))
    p["data"]["pack"]["options"][0]["fee"] = 12000
    save(c, admin, p)
    assert ok(c.post(OPEN, json={"key": k}))["pack"]["options"][0]["fee"] == "10000"   # the change is not sent yet
    assert send(c, admin, p)[1] == k                                                     # the same link
    yes = {"key": k, "choice": choice, "name": "Asha Rao", "designation": "Director", "agree": True}
    assert c.post(f"{OPEN}/accept", json={**yes, "version": 1}).status_code == 409
    assert c.post(f"{OPEN}/accept", json={**yes, "version": 2, "agree": False}).status_code == 422
    assert c.post(f"{OPEN}/accept", json={**yes, "version": 2, "choice": {}}).status_code == 422
    ok(c.post(f"{OPEN}/accept", json={**yes, "version": 2}))
    assert c.post(f"{OPEN}/accept", json={**yes, "version": 2}).status_code == 409 and c.post(f"{OPEN}/decline", json={"key": k, "version": 2}).status_code == 409
    assert c.post(f"{OPEN}/pdf", json={"key": k}).content.startswith(b"%PDF")
    assert c.put(f"{URL}/{p['id']}", headers=admin, json={"rev": 9, "data": p["data"]}).status_code == 409

    # nobody added the client yet, so nothing goes across
    mine = lambda: next((x for x in ok(c.get("/api/tracker/state", headers=key))["proposals"] if x["id"] == p["id"]), None)
    assert mine() is None
    assert c.post(f"{URL}/{p['id']}/client", headers=admin, json={"name": "Sample Foods", "entity_type": "LLP", "partner": 99}).status_code == 422
    ok(c.post(f"{URL}/{p['id']}/client", headers=admin, json={"name": "Sample Foods", "entity_type": "Private Limited Company", "partner": 1, "employee": 3}))
    x = mine()
    assert x["client"] is None and x["add"]["mobile"] == "98450 00000" and x["accepted_by"] == "Asha Rao, Director" and x["accepted_on"] == today().isoformat()
    work = {w["key"]: w for w in x["work"]}
    assert set(work) == {"a.main", "svc:registration:1", "svc:registration:2", "svc:recurring:5"}        # Basic: only the first group
    assert work["a.main"]["company"] and work["a.main"]["steps"][-1] == "Additional director x 2" and work["svc:registration:1"]["waits"] == "a.main"
    ok(c.post("/api/tracker/proposals", headers=key, json={"items": [{"id": p["id"], "problem": "Choose another"}]}))
    assert mine() is None and ok(c.get(f"{URL}/{p['id']}", headers=admin))["tracker"]["problem"] == "Choose another"
    ok(c.post(f"{URL}/{p['id']}/client", headers=admin, json={"client": 11}))
    assert mine()["client"] == 11
    ok(c.post("/api/tracker/proposals", headers=key, json={"items": [{"id": p["id"], "client": 11, "client_name": "Sample Traders", "work": [{"key": "a.main", "status": "completed", "label": "Done"}]}]}))
    row = next(r for r in ok(c.get(URL, headers=admin)) if r["id"] == p["id"])
    assert mine() is None and (row["status"], row["made"], row["done"], row["work"]) == ("accepted", True, 1, 4)
    assert c.post(f"{URL}/{p['id']}/client", headers=admin, json={"client": 11}).status_code == 409


def test_premium_makes_every_task_with_what_it_waits_for(c, admin, firm):
    p = draft(c, admin, firm, services=[])
    send(c, admin, p)
    ok(c.post(f"{URL}/{p['id']}/accept", headers=admin, json={"name": "Asha", "how": "on the phone", "choice": {"option": "premium"}}))
    work = sql("SELECT tracker FROM proposals WHERE id = :i", i=p["id"])[0][0]["work"]
    assert {w["key"]: (w["waits"], w["due"]) for w in work} == {"a.main": ("", "days"), "b.main": ("a.main", "days"), "c.board": ("a.main", "days"), "c.shares": ("a.main", "days"), "c.inc20a": ("a.main", "days"),
                                                                "d.annual": ("a.main", "agm"), "d.dpt3": ("a.main", "june30")}


def test_expired_withdrawn_declined_and_wrong_links(c, admin, firm):
    p = draft(c, admin, firm)
    _, k = send(c, admin, p)
    sql("UPDATE proposals SET valid_until = :d WHERE id = :i", d=today() - timedelta(days=1), i=p["id"])
    assert ok(c.post(OPEN, json={"key": k}))["status"] == "expired"
    assert c.post(f"{OPEN}/accept", json={"key": k, "version": 1, "name": "Asha", "agree": True, "choice": {"option": "basic"}}).status_code == 409
    ok(c.post(f"{URL}/{p['id']}/withdraw", headers=admin))
    for path in ("", "/quote", "/pdf", "/logo", "/qr"):
        assert c.post(OPEN + path, json={"key": k}).status_code == 410 and c.post(OPEN + path, json={"key": "x"}).status_code == 410
    p = draft(c, admin, firm)
    _, k = send(c, admin, p)
    ok(c.post(f"{OPEN}/decline", json={"key": k, "version": 1, "reason": "Too high"}))
    assert next(r for r in ok(c.get(URL, headers=admin)) if r["id"] == p["id"])["answer"]["reason"] == "Too high"
    n = ok(c.get(f"{URL}/{ok(c.post(f'{URL}/{p["id"]}/copy', headers=admin, json={'entity_id': firm['id']}))['id']}", headers=admin))
    assert n["status"] == "draft" and n["number"] != p["number"] and n["data"]["pack"]


def test_what_stops_sending(c, admin, firm):
    p = draft(c, admin, firm)
    p["data"]["pack"]["options"][1]["fee"] = 0
    p = save(c, admin, p)
    assert c.post(f"{URL}/{p['id']}/send", headers=admin).status_code == 422
    p["data"]["pack"]["options"][1]["off"] = True
    p["data"]["pack"]["extras"][0]["fee"] = 0
    p = save(c, admin, p)
    assert p["missing"] == ["Fill the fee of Additional director, or delete it"]
    p["data"]["pack"]["extras"][0]["fee"] = 1500
    p = save(c, admin, p)
    other = ok(c.get(f"{SETUP}/firms", headers=admin))[1]
    ok(c.put(f"{URL}/{p['id']}", headers=admin, json={"rev": p["rev"], "data": p["data"], "entity_id": other["id"]}))
    r = c.post(f"{URL}/{p['id']}/send", headers=admin)
    assert r.status_code == 422 and "bank account" in r.text                                # the other firm has no bank details yet
    ok(c.delete(f"{URL}/{p['id']}", headers=admin))


def test_two_that_wait_for_each_other():
    d = ct.Data(services=[ct.Service(ref=f"onetime:{i}", kind="onetime", name=str(i), waits=f"svc:onetime:{3 - i}") for i in (1, 2)])
    assert sorted(x["waits"] for x in ct.work(d, ct.Choice())) != ["svc:onetime:1", "svc:onetime:2"]


def test_two_services_both_show_in_scope_and_payment(c, admin, firm):
    """One without scope text and charged yearly was left out of both."""
    import io

    import pypdfium2 as pdfium
    p = ok(c.post("/api/proposals", json={"entity_id": firm["id"]}, headers=admin))
    p = ok(c.get(f"/api/proposals/{p['id']}", headers=admin))
    one = {"kind": "registration", "scope": [{"name": "", "often": "", "lines": []}]}
    p["data"] |= {"advance": "full", "client": {**p["data"]["client"], "name": "Sample Two LLP"}, "services": [
        {**one, "ref": "registration:1", "name": "GST Registration", "scope": [{"name": "Registration", "lines": ["Filing"]}], "fee": {"kind": "once", "amount": 5000}},
        {**one, "ref": "registration:2", "name": "Professional Tax Registration", "fee": {"kind": "year", "amount": 5000}}]}
    p = save(c, admin, p)
    t = p["sums"][""]
    assert t["advance_total"] == "11800.00" and [x for x, _ in t["advance_parts"]] == ["GST Registration", "Professional Tax Registration, first year"]
    doc = pdfium.PdfDocument(io.BytesIO(c.get(f"/api/proposals/{p['id']}/pdf", headers=admin).content))
    pages = [" ".join(doc[i].get_textpage().get_text_range().split()) for i in range(len(doc))]
    for title in ("Scope of Work", "Commercials", "Payment"):
        assert any(title in x and "GST Registration" in x and "Professional Tax Registration" in x for x in pages), title
    p["data"]["advance_year"] = False
    assert save(c, admin, p)["sums"][""]["advance_total"] == "5900.00"


def test_a_task_added_after_the_work_was_made(c, admin, key, firm):
    p = ok(c.get(f"{URL}/{ok(c.post(URL, headers=admin, json={'entity_id': firm['id']}))['id']}", headers=admin))
    p["data"] |= {"client": {**p["data"]["client"], "name": "Sample Traders", "tracker_id": 11}, "services": [
        {"ref": "registration:1", "kind": "registration", "name": "GST Registration", "scope": [], "fee": {"kind": "once", "amount": 5000}}]}
    p = save(c, admin, p)
    at, new = f"{URL}/{p['id']}/task", {"title": "Letter to the bank", "due": (today() + timedelta(days=4)).isoformat(), "employee": 3, "steps": ["Draft", "Send"]}
    assert c.post(at, headers=admin, json=new).status_code == 409                    # not accepted yet
    _, k = send(c, admin, p)
    ok(c.post(f"{OPEN}/accept", json={"key": k, "version": 1, "choice": {}, "name": "Asha", "agree": True}))
    ok(c.post("/api/tracker/proposals", headers=key, json={"items": [{"id": p["id"], "client": 11, "client_name": "Sample Traders", "work": [{"key": "svc:registration:1", "status": "open", "label": "On"}]}]}))
    mine = lambda: next((x for x in ok(c.get("/api/tracker/state", headers=key))["proposals"] if x["id"] == p["id"]), None)
    assert mine() is None
    for bad in ({"due": (today() - timedelta(days=1)).isoformat()}, {"employee": 77}, {"ref": "registration:99"}, {"ref": "recurring:5"}, {"title": ""}):
        assert c.post(at, headers=admin, json={**new, **bad}).status_code == 422, bad
    t = ok(c.post(at, headers=admin, json=new))["tracker"]
    assert t["made"] and t["waiting"] == [{"title": "Letter to the bank", "due": new["due"]}]
    w = mine()["work"][-1]
    assert (w["key"], w["on"], w["employee"], w["steps"]) == ("more:1", new["due"], 3, ["Draft", "Send"])
    ok(c.post("/api/tracker/proposals", headers=key, json={"items": [{"id": p["id"], "client": 11, "client_name": "Sample Traders", "work": [{"key": x, "status": "open", "label": "On"} for x in ("svc:registration:1", "more:1")]}]}))
    assert mine() is None and ok(c.get(f"{URL}/{p['id']}", headers=admin))["tracker"]["waiting"] == []


def test_services_of_the_firms_own(c, admin, key, firm):
    at = f"{SETUP}/services"
    assert c.post(at, headers=admin, json={"name": "GST  registration"}).status_code == 409                    # the tracker has it
    pay = ok(c.post(at, headers=admin, json={"name": "Payroll", "kind": "recurring"}))
    cfo = ok(c.post(at, headers=admin, json={"name": "CFO services", "kind": "recurring", "task": False}))
    assert pay["ref"].startswith("own:") and pay["setup"]["fee"]["kind"] == "employees" and pay["setup"]["scope"][0]["lines"]     # the usual text for payroll
    assert c.post(at, headers=admin, json={"name": "payroll"}).status_code == 409
    ok(c.put(f"{at}/{cfo['ref']}", headers=admin, json={**cfo["setup"], "fee": {"kind": "month", "amount": 25000}, "own": {"name": "Virtual CFO"}}))
    mine = {s["ref"]: s for s in ok(c.get(SETUP, headers=admin))["services"]}
    assert mine[cfo["ref"]]["name"] == "Virtual CFO" and mine[cfo["ref"]]["task"] is False and mine[cfo["ref"]]["setup"]["fee"]["amount"] == "25000"
    ok(c.put("/api/tracker/lists", headers=key, json=LISTS))                                                      # the tracker's list does not remove them
    assert cfo["ref"] in {s["ref"] for s in ok(c.get(SETUP, headers=admin))["services"]}

    def one(*rows):
        p = ok(c.get(f"{URL}/{ok(c.post(URL, headers=admin, json={'entity_id': firm['id']}))['id']}", headers=admin))
        p["data"] |= {"client": {**p["data"]["client"], "name": "Sample Traders", "tracker_id": 11}, "services": list(rows)}
        p = save(c, admin, p)
        _, k = send(c, admin, p)
        ok(c.post(f"{OPEN}/accept", json={"key": k, "version": 1, "choice": {}, "name": "Asha", "agree": True}))
        return p, next((x for x in ok(c.get("/api/tracker/state", headers=key))["proposals"] if x["id"] == p["id"]), None)

    a = {"ref": pay["ref"], "kind": "recurring", "name": "Payroll", "scope": pay["setup"]["scope"], "fee": {"kind": "month", "amount": 5000}, "start": "2027-04-01"}
    b = {"ref": cfo["ref"], "kind": "recurring", "name": "Virtual CFO", "scope": [], "fee": {"kind": "month", "amount": 25000}, "task": False}
    p, x = one(a, b)
    assert [d["name"] for d in p["data"]["docs"]] == ["Employee details and salary structure"]
    assert [(w["title"], w["on"]) for w in x["work"]] == [("Payroll", "2027-04-01")]
    p, x = one(b)
    assert x is None and ok(c.get(f"{URL}/{p['id']}", headers=admin))["work"] == 0                              # nothing to make there
    assert [y["name"] for y in ok(c.get(f"{URL}/{p['id']}/invoice", headers=admin))["lines"]] == ["Virtual CFO, monthly fee"]
    assert c.delete(f"{at}/registration:1", headers=admin).status_code == 404
    d = ok(c.get(f"{URL}/{ok(c.post(URL, headers=admin, json={'entity_id': firm['id']}))['id']}", headers=admin))
    d["data"]["services"] = [a]
    d = save(c, admin, d)
    ok(c.delete(f"{at}/{pay['ref']}", headers=admin))
    assert pay["ref"] not in {s["ref"] for s in ok(c.get(SETUP, headers=admin))["services"]}
    assert save(c, admin, d)["data"]["docs"] == d["data"]["docs"]                                                # a proposal that has it keeps its papers
    ok(c.post(at, headers=admin, json={"name": "Payroll"}))                                                       # the name is free again
