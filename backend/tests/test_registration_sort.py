"""Files attached to a registration in the work tracker, and the document each goes under here."""

import time
from datetime import date
from types import SimpleNamespace

import pytest

from fastapi import HTTPException

from app.registration import rules, sort, source
from test_drafting import make_pdf
from test_registration import ANSWERS, PEOPLE, admin, c, full, get, key, photo, staff  # noqa: F401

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


THERE: dict[int, bytes] = {}  # the files as the work tracker has them


@pytest.fixture(autouse=True)
def tracker_files(monkeypatch):
    def fetch(base, tracker_id, k):
        if k != f"key-of-file-number-{tracker_id}" or tracker_id not in THERE:
            raise HTTPException(404, "This file is not in Work Tracker any more")
        return THERE[tracker_id]

    monkeypatch.setattr(source, "_fetch", fetch)


def put(c, key, *files, **kw):  # noqa: F811
    r = c.put("/api/tracker/registrations", headers=key, json={"clients": [{"id": 5001, "pan": "AAAFT4321D", "registrations": [
        {"id": 901, "status": "wip", "files": [dict(id=a, label=b, filename=n, size=len(THERE.get(a, b"")), key=f"key-of-file-number-{a}") for a, b, n in files], **kw}]}]})
    assert r.status_code == 200, r.text
    return r.json()


def held(c, key):  # noqa: F811
    return next(x for x in c.get("/api/tracker/state", headers=key).json()["registrations"]["known"] if x["tracker_id"] == 901)["held"]


def settled(c, admin, rid):  # noqa: F811
    for _ in range(100):
        x = get(c, admin, rid)
        if not any(f["state"] == "sorting" for f in x["tracker_files"]) and not any(f["state"] == "reading" for i in x["items"] for f in i["files"]):
            return x
        time.sleep(0.1)
    raise AssertionError("still sorting")


def test_they_come_and_go_to_their_places(c, admin, key, reg):  # noqa: F811
    all_ = [(1, PAN, "PAN card.pdf"), (2, PERSON, "Aadhaar Anil.pdf"), (3, BILL, "bill.pdf"), (4, "Photograph of proprietor / partners / directors", "IMG_7.jpg"), (5, "Something else", "notes.pdf")]
    data = {1: make_pdf(["INCOME TAX DEPARTMENT", "Sorted Associates", "AAAFT4321D"]), 2: make_pdf(["Anil Sample", "1234 5678 9012"]), 3: make_pdf(["Electricity bill", "Ramesh Sample"]), 4: photo(), 5: make_pdf(["notes"])}
    THERE.update(data)
    rid = put(c, key, *all_)["here"]["901"]
    put(c, key, *all_)  # again, and it changes nothing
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

    # removed here: it doesn't come back. Removed there: it goes here too
    pan = next(i for i in x["items"] if i["key"] == "pan")["files"][0]
    assert c.delete(f"/api/registrations/files/{pan['id']}", headers=admin).status_code == 200
    put(c, key, *all_[:3])
    x = get(c, admin, rid)
    assert x["tracker_files"] == [] and not next(i for i in x["items"] if i["key"] == "pan")["files"]
    assert next(i for i in x["items"] if i["key"] == "aadhaar:p1")["files"]

    # one that comes later goes to its place at once
    THERE[7] = make_pdf(["Sunita Sample ABCPR9876L"])
    put(c, key, *all_[:3], (7, PAN, "PAN Sunita.pdf"))
    x = settled(c, admin, rid)
    assert x["tracker_files"] == [] and next(i for i in x["items"] if i["key"] == "person_pan:p2")["files"]


def test_scans_are_drawn_one_at_a_time():
    from concurrent.futures import ThreadPoolExecutor

    from app.core import pdf

    data = [make_pdf([f"page {n}"]) for n in range(8)]
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(lambda d: [im.size for im in pdf.pictures(d, 150, range(pdf.count(d)))], data * 6))
    assert len(got) == 48 and all(x and x[0][0] > 500 for x in got)


def test_a_ticked_one_is_held_and_the_rest_follow_the_tracker(c, admin, key, reg):  # noqa: F811
    from sqlalchemy import select

    from app.core.db import db_session
    from app.models import Client, RegFile

    rid = put(c, key, (2, PERSON, "Aadhaar Anil.pdf"), (7, PAN, "PAN Sunita.pdf"))["here"]["901"]
    of = lambda k: next(i for i in get(c, admin, rid)["items"] if i["key"] == k)  # noqa: E731
    card = of("person_pan:p2")
    with db_session(None, True) as db:
        firm = db.get(Client, reg).firm_id
    with db_session(firm) as db:
        assert db.get(RegFile, card["files"][0]["id"]).storage_key is None  # nothing is kept here
        assert db.scalars(select(RegFile.storage_key).where(RegFile.client_id == reg)).all() == [None, None]
    assert held(c, key) == []
    assert c.post(f"/api/registrations/items/{card['id']}/ok", headers=admin, json={}).status_code == 200
    assert held(c, key) == [7]
    put(c, key)  # both are gone there: only the ticked one is still named here
    assert of("person_pan:p2")["files"] and not of("aadhaar:p1")["files"] and of("aadhaar:p1")["status"] == "missing"
    gone = THERE.pop(7)
    r = c.get(f"/api/registrations/files/{card['files'][0]['id']}", headers=admin)
    assert r.status_code == 404 and "Work Tracker" in r.json()["detail"]
    THERE[7] = gone
    assert c.post(f"/api/registrations/items/{card['id']}/undo", headers=admin).status_code == 200
    put(c, key)
    assert not of("person_pan:p2")["files"] and held(c, key) == []


def test_one_that_could_not_be_reached_is_tried_again(c, admin, key, reg):  # noqa: F811
    one = (11, PAN, "PAN Anil.pdf")
    rid = put(c, key, one)["here"]["901"]
    x = settled(c, admin, rid)
    assert [f["state"] for f in x["tracker_files"]] == ["new"]
    THERE[11] = make_pdf(["Anil Sample ABCPS1234K"])
    put(c, key, one)
    assert settled(c, admin, rid)["tracker_files"] == []


def test_fetching(monkeypatch):
    import httpx

    monkeypatch.undo()
    with pytest.raises(HTTPException) as e:
        source._fetch("", 1, "k")
    assert e.value.status_code == 409
    seen = []

    def stream(method, url, **kw):
        seen.append((url, kw["headers"], kw["follow_redirects"]))
        return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(302 if url.endswith("/2") else 200, content=b"abc"))).stream(method, url)

    monkeypatch.setattr(source.httpx, "stream", stream)
    assert source._fetch("https://t.example.com", 1, "k") == b"abc"
    assert seen == [("https://t.example.com/my-accountant/files/1", {"X-File-Key": "k"}, False)]
    with pytest.raises(HTTPException) as e:
        source._fetch("https://t.example.com", 2, "k")
    assert e.value.status_code == 502


def test_deleting_a_registration(c, admin, staff, key, reg):  # noqa: F811
    from sqlalchemy import select

    from app.core.db import db_session
    from app.models import Client, Draft, RegFile, RegItem, Registration, RegTrackerFile, User

    rid = put(c, key, (7, PAN, "PAN Sunita.pdf"))["here"]["901"]
    x = settled(c, admin, rid)
    card = next(i for i in x["items"] if i["key"] == "person_pan:p2")
    assert c.post(f"/api/registrations/items/{card['id']}/ok", headers=admin, json={}).status_code == 200 and held(c, key) == [7]
    row = next(y for y in c.get("/api/registrations", headers=admin).json() if y["id"] == rid)
    assert row["can_delete"] and x["can_delete"]
    assert c.delete(f"/api/registrations/{rid}", headers=staff).status_code in (403, 404)
    with db_session(None, True) as db:
        firm = db.get(Client, reg).firm_id
    with db_session(firm) as db:
        d = Draft(firm_id=firm, client_id=reg, kind="authority", title="Letter", created_by=db.scalar(select(User.id).where(User.email == "admin@sreshta.local")))
        db.add(d)
        db.flush()
        db.get(RegItem, card["id"]).draft_id = did = d.id
        db.get(Registration, rid).gstin = "29AAAFT4321D1Z5"
    assert c.delete(f"/api/registrations/{rid}", headers=admin).status_code == 409                       # finished work stays
    with db_session(firm) as db:
        db.get(Registration, rid).gstin = None
    assert c.delete(f"/api/registrations/{rid}", headers=admin).status_code == 200
    assert c.get(f"/api/registrations/{rid}", headers=admin).status_code == 404
    with db_session(firm) as db:
        assert db.get(Draft, did) is None and not any(db.scalars(select(t.id).where(t.client_id == reg)).all() for t in (RegItem, RegFile, RegTrackerFile))
    assert "901" not in put(c, key, (7, PAN, "PAN Sunita.pdf"))["here"]                                     # the tracker does not bring it back
    assert held(c, key) == [] and not any(y["client_id"] == reg for y in c.get("/api/registrations", headers=admin).json())
    assert "deleted" in c.get("/api/registrations/find?tracker=901", headers=admin).json()["detail"]
    # one started here, deleted before the tracker's own number came
    new = c.post("/api/registrations", headers=admin, json={"client_id": reg}).json()["id"]
    assert c.delete(f"/api/registrations/{new}", headers=admin).status_code == 200
    r = c.put("/api/tracker/registrations", headers=key, json={"clients": [{"id": 5001, "pan": "AAAFT4321D", "registrations": [{"id": 902, "status": "wip", "started_here": new}]}]})
    assert r.json()["here"] == {}
    s = c.get("/api/tracker/state", headers=key).json()["registrations"]
    assert new not in {y["id"] for y in s["new"]} and next(y for y in s["known"] if y["tracker_id"] == 902)["now"] == "Deleted in My Accountant"


def test_deleting_the_client(c, admin, key, reg):  # noqa: F811
    put(c, key, (8, "Else", "left.pdf"))
    r = c.post(f"/api/admin/clients/{reg}/delete", headers=admin, json={"confirm_name": "Sorted Associates"})
    assert r.status_code == 200, r.text
