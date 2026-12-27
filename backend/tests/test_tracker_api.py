"""What the work tracker may send and read with its key, and what the client then sees."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from test_portal import PDF, _add, _h, _join, _staff

URL = "/api/tracker/clients"


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as cl:
        yield cl


@pytest.fixture(scope="module")
def admin(c):
    return _staff(c, "admin@sreshta.local")


@pytest.fixture(scope="module")
def key(c, admin):
    return _h(c.post("/api/admin/tracker/key", headers=admin).json()["key"])


@pytest.fixture(scope="module")
def co(c, admin):
    return c.post("/api/admin/clients", headers=admin, json={"name": "Tracker Alpha", "gstin": "29TRKAL1234F1Z5"}).json()["id"]


def item(task_id=1, **kw):
    return {"task_id": task_id, "name": "GSTR-3B", "period": "November 2026", "due_on": "2026-12-20", "status": "wip", **kw}


def put(c, key, *items, tid=501, pan="TRKAL1234F"):
    r = c.put(f"{URL}/{tid}", headers=key, json={"pan": pan, "items": list(items)})
    assert r.status_code == 200, r.text
    return r.json()


def see(c, admin, co, level="admin"):
    return c.get(f"/api/clients/{co}/portal/preview?level={level}", headers=admin).json()


def test_the_key_opens_only_the_trackers_routes(c, admin, key):
    n = 0
    for path, ops in app.openapi()["paths"].items():
        for m in ops:
            url = path.replace("{", "").replace("}", "")
            if path.startswith("/api/tracker/"):
                assert c.request(m, url, headers=admin).status_code == 401, path
                n += 1
            elif c.request(m, url).status_code == 401:
                assert c.request(m, url, headers=key).status_code == 401, path
    assert n >= 7
    assert c.post("/api/admin/tracker/key", headers=_staff(c, "staff@sreshta.local")).status_code == 403


def test_matched_on_pan_and_never_added_by_itself(c, admin, key, co):
    before = len(c.get("/api/admin/clients", headers=admin).json())
    assert put(c, key, item(9), tid=900, pan="NOONE1234F") == {"matched": None, "same_pan": 0}
    assert put(c, key, item(9), tid=901, pan=None)["matched"] is None
    assert put(c, key, item())["matched"] == {"id": co, "name": "Tracker Alpha"}
    assert put(c, key, item(9), tid=902)["matched"] is None  # the same PAN again: already taken
    assert len(c.get("/api/admin/clients", headers=admin).json()) == before
    assert co not in [x["id"] for x in c.get(URL, headers=key).json()]
    assert c.post(f"{URL}/900/link", headers=key, json={"name": "tracker alpha"}).status_code == 409
    assert c.post(f"{URL}/900/link", headers=key, json={"client_id": co}).status_code == 409
    new = c.post(f"{URL}/900/link", headers=key, json={"name": "Tracker Beta", "pan": "noone1234f"}).json()["matched"]
    assert put(c, key, item(9), tid=900, pan="NOONE1234F")["matched"] == new
    r = c.put(f"{URL}/900", headers=key, json={"pan": None, "items": [item(1)]})  # another client's task
    assert r.status_code == 409


def test_asking_sending_and_accepting(c, admin, key, co):
    ask = item(ask="Purchase bills", ask_by="2026-12-28", reason="Two bills are missing", status="data_awaited")
    put(c, key, ask)
    home = see(c, admin, co)
    i, r = home["compliance"][0], home["requests"][0]
    assert (i["stage"], i["reason"], i["ask"], i["request_id"]) == ("you", "Two bills are missing", "Purchase bills", r["id"])
    assert (r["title"], r["note"], r["due_on"]) == ("Purchase bills", "For GSTR-3B, November 2026", "2026-12-28")
    put(c, key, ask)
    assert len(see(c, admin, co)["requests"]) == 1  # sent again, asked once

    client = _join(c, _add(c, admin, co, "clerk@tracker.example.com", "staff")["invite_key"])[0]
    assert c.post(f"/api/portal/requests/{r['id']}/files", headers=client, files={"files": ("bill.pdf", PDF)}).status_code == 200
    got = next(x for x in c.get("/api/tracker/state", headers=key).json()["requests"] if x["task_id"] == 1)
    assert got["status"] == "received" and see(c, admin, co)["compliance"][0]["stage"] == "sent"
    f = got["files"][0]
    assert c.get(f"/api/tracker/tasks/1/files/{f['id']}", headers=key).content == PDF
    assert c.get(f"/api/tracker/tasks/9/files/{f['id']}", headers=key).status_code == 404
    other = c.post(f"/api/clients/{co}/portal/docs", headers=admin, data={"category": "GST", "title": "x"}, files={"file": ("x.pdf", PDF)}).json()["id"]
    assert c.get(f"/api/tracker/tasks/1/files/{other}", headers=key).status_code == 404  # the company folder is not the tracker's

    assert c.post("/api/tracker/tasks/1/answer", headers=key, json={"accept": False}).status_code == 400
    c.post("/api/tracker/tasks/1/answer", headers=key, json={"accept": False, "reply": "Page 2 is missing"})
    assert see(c, admin, co)["requests"][0]["reply"] == "Page 2 is missing" and see(c, admin, co)["compliance"][0]["stage"] == "you"
    put(c, key, item(ask="Bank statement"))  # something else is needed: the first stays, with its file, as done
    assert sorted((x["title"], x["status"]) for x in see(c, admin, co)["requests"]) == [("Bank statement", "open"), ("Purchase bills", "accepted")]
    put(c, key, item(ask="Bank statement", reason="internal", status="completed", completed_on="2026-12-27", ack_number="AA29"))
    home = see(c, admin, co)
    i = home["compliance"][0]
    assert (i["stage"], i["completed_on"], i["ack_number"], i["reason"], i["ask"]) == ("done", "2026-12-27", "AA29", None, None)
    assert [x["title"] for x in home["requests"]] == ["Purchase bills"]


def test_client_staff_are_not_shown_what_is_asked_of_the_admin(c, admin, key, co):
    put(c, key, item(ask="Salary sheet", admin_only=True, status="data_awaited"))
    i = see(c, admin, co, "staff")["compliance"][0]
    assert i["stage"] == "you" and i["ask"] is None and i["request_id"] is None
    assert see(c, admin, co)["compliance"][0]["ask"] == "Salary sheet"


def test_unsharing_and_deleting(c, admin, key, co):
    assert c.delete(f"{URL}/501", headers=key).status_code == 200
    home = see(c, admin, co)
    assert home["compliance"] == [] and [x["title"] for x in home["requests"]] == ["Purchase bills"]
    put(c, key, item(ask="Bills"))
    r = c.post(f"/api/admin/clients/{co}/delete", headers=admin, json={"confirm_name": "Tracker Alpha"})
    if r.status_code in (404, 405):
        r = c.request("DELETE", f"/api/admin/clients/{co}", headers=admin, json={"confirm_name": "Tracker Alpha"})
    assert r.status_code == 200, r.text
    assert 501 not in [x["tracker_id"] for x in c.get("/api/tracker/state", headers=key).json()["clients"]]


def test_a_withdrawn_key_stops(c, admin, key):
    assert c.get("/api/admin/tracker", headers=admin).json()["connected"]
    c.delete("/api/admin/tracker/key", headers=admin)
    assert c.get("/api/tracker/state", headers=key).status_code == 401


def test_clients_ticked_in_the_tracker_are_added(c, admin):
    key = _h(c.post("/api/admin/tracker/key", headers=admin).json()["key"])  # an earlier test took the key back
    c.post("/api/admin/clients", headers=admin, json={"name": "Adding Alpha", "gstin": "29ADDAL1234F1Z5"})
    c.post("/api/admin/clients", headers=admin, json={"name": "Blank & Co Private Limited"})
    rows = [{"id": 1, "name": "Alpha renamed", "pan": "ADDAL1234F"}, {"id": 2, "name": "Blank and Co Pvt. Ltd.", "pan": "BLKCO1234B", "gstin": "29BLKCO1234B1Z5"},
            {"id": 3, "name": "Adding Alpha", "pan": "OTHER1234X"}, {"id": 4, "name": "Tracker Gamma", "pan": "GAMMA1234G", "gstin": "29OTHER1234X1Z5"},
            {"id": 5, "name": "Gamma branch", "pan": "GAMMA1234G"}]
    ask = lambda save: [(x["how"], x["done"]) for x in c.post(f"{URL}/add", headers=key, json={"clients": rows, "save": save}).json()["clients"]]  # noqa: E731
    mine = lambda: {x["name"]: (x["pan"], x["gstin"]) for x in c.get("/api/admin/clients", headers=admin).json()}  # noqa: E731
    before = mine()
    assert ask(False) == [("there", False), ("no_pan", False), ("other_pan", False), ("new", False), ("new", False)] and mine() == before
    assert ask(True) == [("there", False), ("no_pan", True), ("other_pan", False), ("new", True), ("there", False)]
    after = mine()
    assert after["Blank & Co Private Limited"] == ("BLKCO1234B", "29BLKCO1234B1Z5") and after["Tracker Gamma"] == ("GAMMA1234G", None)
    assert len(after) == len(before) + 1 and after["Adding Alpha"] == before["Adding Alpha"]
    assert [x[0] for x in ask(True)] == ["there", "there", "other_pan", "there", "there"] and mine() == after
    assert "GAMMA1234G" in c.get("/api/tracker/state", headers=key).json()["pans"]
    assert c.post(f"{URL}/add", headers=key, json={"clients": [{"id": 1, "name": "X", "pan": "bad"}]}).status_code == 422
