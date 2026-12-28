"""Files attached to a registration in the work tracker, and the document each goes under here."""

import base64
import time
from datetime import date
from types import SimpleNamespace

import pytest

from app.core.storage import storage
from app.registration import rules, sort
from test_drafting import make_pdf
from test_registration import ANSWERS, PEOPLE, admin, c, full, get, key, photo  # noqa: F401

PAN = "PAN of the business / proprietor"
PERSON = "Aadhaar of proprietor / partners / directors"
BILL = "Address proof of principal place of business"


def where(label, name, text="", **kw):
    d = full(**kw)
    items = [SimpleNamespace(**{**w, "off": False}) for w in rules.wanted(rules.DEFAULTS, d, date(2027, 1, 1))]
    return [i.key for i in sort.decide(items, d, label, name, text)]


def test_the_name_and_the_text_decide():
    assert where(PAN, "scan1.pdf", "INCOME TAX DEPARTMENT Sample Associates AAAFS1234C") == ["pan"]
    assert where(PAN, "PAN Anil.pdf") == ["person_pan:p1"]
    assert where(PAN, "scan2.pdf", "ANIL SAMPLE MOHAN SAMPLE ABCPS1234K") == ["person_pan:p1"]
    assert where(PAN, "scan3.pdf") == []  # nobody can tell
    assert where(PERSON, "cards.pdf", "Anil Sample 1980 ... Sunita Sample 1984") == ["aadhaar:p1"]  # only who signs
    assert where(PAN, "cards.pdf", "ABCPS1234K and ABCPR9876L") == ["person_pan:p1", "person_pan:p2"]
    assert where("Photograph of proprietor / partners / directors", "IMG_1.jpg") == []
    assert where("Photograph of proprietor / partners / directors", "sunita.jpg") == ["photo:p2"]
    assert where("Constitution document (partnership deed / COI / LLP agreement)", "x.pdf") == ["deed"]
    assert where("Cancelled cheque or bank statement", "x.pdf") == ["bank"]
    assert where("Rent agreement or NOC from owner", "x.pdf") == ["noc"]
    assert where("Rent agreement or NOC from owner", "x.pdf", premises="rented", agreement="registered") == ["agreement"]
    assert where("Authorisation letter / board resolution", "x.pdf") == ["authority"]
    assert where("Shop photo licence", "company panel.pdf") == []
    assert len(where(BILL, "Electricity bill.pdf")) == 1


def test_a_company():
    kw = dict(entity="company", cin="U72900KA2020PTC123456", pan="AAACS1234C")
    assert where("Constitution document (partnership deed / COI / LLP agreement)", "x.pdf", **kw) == ["coi"]
    assert where("Authorisation letter / board resolution", "x.pdf", **kw) == ["resolution"]


# ---- the whole way ---------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def reg(c, admin, key):  # noqa: F811
    co = c.post("/api/admin/clients", headers=admin, json={"name": "Sorted Associates", "pan": "AAAFT4321D"}).json()["id"]
    return co


def put(c, key, *files, **kw):  # noqa: F811
    r = c.put("/api/tracker/registrations", headers=key, json={"clients": [{"id": 5001, "pan": "AAAFT4321D", "registrations": [{"id": 901, "status": "wip", "files": [dict(id=a, label=b, filename=n) for a, b, n in files], **kw}]}]})
    assert r.status_code == 200, r.text
    return r.json()


def send(c, key, n, label, name, data):  # noqa: F811
    return c.put("/api/tracker/registrations/901/files", headers=key, json={"id": n, "label": label, "filename": name, "data": base64.b64encode(data).decode()})


def settled(c, admin, rid):  # noqa: F811
    for _ in range(100):
        x = get(c, admin, rid)
        if not any(f["state"] == "sorting" for f in x["tracker_files"]) and not any(f["state"] == "reading" for i in x["items"] for f in i["files"]):
            return x
        time.sleep(0.1)
    raise AssertionError("still sorting")


def test_they_come_and_go_to_their_places(c, admin, key, reg):  # noqa: F811
    all_ = [(1, PAN, "PAN card.pdf"), (2, PERSON, "Aadhaar Anil.pdf"), (3, BILL, "bill.pdf"), (4, "Photograph of proprietor / partners / directors", "IMG_7.jpg"), (5, "Something else", "notes.pdf")]
    got = put(c, key, *all_)
    rid = got["here"]["901"]
    assert [w["file"] for w in got["want"]] == [1, 2, 3, 4, 5] and got["want"][0]["registration"] == 901 and not got["more"]
    data = {1: make_pdf(["INCOME TAX DEPARTMENT", "Sorted Associates", "AAAFT4321D"]), 2: make_pdf(["Anil Sample", "1234 5678 9012"]), 3: make_pdf(["Electricity bill", "Ramesh Sample"]), 4: photo(), 5: make_pdf(["notes"])}
    for n, label, name in all_:
        assert send(c, key, n, label, name, data[n]).status_code == 200
    assert send(c, key, 1, PAN, "PAN card.pdf", data[1]).status_code == 200  # again, and it changes nothing
    assert put(c, key, *all_)["want"] == []
    assert c.put("/api/tracker/registrations/999/files", headers=key, json={"id": 9, "label": "x", "filename": "x.pdf", "data": ""}).status_code == 404
    assert send(c, key, 6, PAN, "bad.exe", b"MZ").status_code == 400

    x = get(c, admin, rid)
    assert [f["state"] for f in x["tracker_files"]] == ["new"] * 5 and x["items"] == []  # waiting for the answers
    assert c.get(f"/api/registrations/tracker-files/{x['tracker_files'][0]['id']}", headers=admin).content == data[1]
    r = c.put(f"/api/registrations/{rid}/details", headers=admin, json={"details": {**ANSWERS, "legal_name": "Sorted Associates", "trade_name": "Sorted Associates", "pan": "AAAFT4321D", "people": PEOPLE}, "rev": x["rev"], "confirm": True})
    assert r.status_code == 200, r.text
    x = settled(c, admin, rid)
    held = {i["key"]: i for i in x["items"] if i["files"]}
    assert {"pan", "aadhaar:p1"} < set(held) and len(held) == 3
    assert held["pan"]["status"] == "check" and held["pan"]["files"][0]["from_tracker"] and held["pan"]["files"][0]["state"] == "ready"
    assert c.get(f"/api/registrations/files/{held['pan']['files'][0]['id']}", headers=admin).content == data[1]
    wait = {f["label"][:5]: f for f in x["tracker_files"]}
    assert set(wait) == {"Photo", "Somet"} and len(wait["Photo"]["fits"]) == 2 and wait["Somet"]["fits"] == []

    # a person places one, and sets the other aside
    p2 = next(i for i in x["items"] if i["key"] == "photo:p2")
    at = f"/api/registrations/tracker-files/{wait['Photo']['id']}"
    assert c.post(f"{at}/place", headers=admin, json={"item_ids": [999999]}).status_code == 404
    assert c.post(f"{at}/place", headers=admin, json={"item_ids": [p2["id"]]}).status_code == 200
    assert c.get(at, headers=admin).status_code == 404
    assert c.post(f"/api/registrations/tracker-files/{wait['Somet']['id']}/place", headers=admin, json={"item_ids": []}).status_code == 200
    x = settled(c, admin, rid)
    f = next(i for i in x["items"] if i["key"] == "photo:p2")["files"][0]
    assert [t["state"] for t in x["tracker_files"]] == ["aside"]

    # it was the other partner
    p1 = next(i for i in x["items"] if i["key"] == "photo:p1")
    assert c.post(f"/api/registrations/files/{f['id']}/move", headers=admin, json={"item_id": p1["id"]}).status_code == 200
    x = get(c, admin, rid)
    assert [(i["key"], len(i["files"])) for i in x["items"] if i["key"].startswith("photo")] == [("photo:p1", 1), ("photo:p2", 0)]
    moved = next(i for i in x["items"] if i["key"] == "photo:p1")["files"][0]
    assert moved["from_tracker"] and c.get(f"/api/registrations/files/{moved['id']}", headers=admin).content == data[4]

    # removed here: it doesn't come back. Removed there: a placed one stays, one set aside goes
    pan = next(i for i in x["items"] if i["key"] == "pan")["files"][0]
    assert c.delete(f"/api/registrations/files/{pan['id']}", headers=admin).status_code == 200
    assert put(c, key, *all_[:3])["want"] == []
    x = get(c, admin, rid)
    assert x["tracker_files"] == [] and not next(i for i in x["items"] if i["key"] == "pan")["files"]
    assert next(i for i in x["items"] if i["key"] == "aadhaar:p1")["files"]

    # one that comes later goes to its place at once
    assert [w["file"] for w in put(c, key, *all_[:3], (7, PAN, "PAN Sunita.pdf"))["want"]] == [7]
    assert send(c, key, 7, PAN, "PAN Sunita.pdf", make_pdf(["Sunita Sample ABCPR9876L"])).status_code == 200
    x = settled(c, admin, rid)
    assert x["tracker_files"] == [] and next(i for i in x["items"] if i["key"] == "person_pan:p2")["files"]


def test_scans_are_drawn_one_at_a_time():
    from concurrent.futures import ThreadPoolExecutor

    from app.core import pdf

    data = [make_pdf([f"page {n}"]) for n in range(8)]
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(lambda d: [im.size for im in pdf.pictures(d, 150, range(pdf.count(d)))], data * 6))
    assert len(got) == 48 and all(x and x[0][0] > 500 for x in got)


def test_deleting_the_client_takes_its_files(c, admin, key, reg):  # noqa: F811
    from sqlalchemy import select

    from app.core.db import db_session
    from app.models import Client, RegTrackerFile

    put(c, key, (8, "Else", "left.pdf"))
    assert send(c, key, 8, "Else", "left.pdf", make_pdf(["left"])).status_code == 200
    with db_session(None, True) as db:
        firm = db.get(Client, reg).firm_id
    with db_session(firm) as db:
        path = storage.path(db.scalar(select(RegTrackerFile.storage_key).where(RegTrackerFile.client_id == reg, RegTrackerFile.tracker_id == 8)))
    assert path.exists()
    r = c.post(f"/api/admin/clients/{reg}/delete", headers=admin, json={"confirm_name": "Sorted Associates"})
    assert r.status_code == 200, r.text
    assert not path.exists()
