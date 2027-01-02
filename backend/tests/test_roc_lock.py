"""ROC > Compliances: what may be deleted, by whom, and how it locks once it is done. Made-up names."""

from datetime import date

import pytest

from tests.test_roc import START, TODAY, c, login, person, put  # noqa: F401
from tests.test_roc_work import PDF, ago, fill

WHY = {"reason": "Typed for the wrong company"}
DONE = "Only a Super Admin"


@pytest.fixture(scope="module")
def w(c, request):  # noqa: F811
    at = request.module.__name__.rsplit("_", 1)[1] + ".test"  # test_roc_edit has the same people
    h = login(c, "admin@sreshta.local")
    cid = c.post("/api/admin/clients", headers=h, json={"name": "Lock Foods Private Limited"}).json()["id"]
    made = {"admin": h, "co": cid}
    for who, can in (("see", ["bills:view"]), ("make", ["bills:view", "bills:prepare"]), ("okay", ["bills:view", "bills:prepare", "bills:approve"])):
        uid = c.post("/api/admin/users", headers=h, json={"name": who, "email": f"{who}@{at}", "password": "Something-1234"}).json()["id"]
        assert c.put(f"/api/admin/users/{uid}/grants", headers=h, json={"client_id": cid, "permissions": can}).status_code == 200
        made[who] = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": f"{who}@{at}", "password": "Something-1234"}).json()["token"]}
    assert c.put(f"/api/roc/clients/{cid}", headers=h, json=START).status_code == 200
    a, b = (person(c, h, cid, n, din=d, address="2 Sample Street") for n, d in (("Asha Sample", "00000001"), ("Bala Sample", "00000002")))
    n = person(c, h, cid, "Nisha Sample", din="00000004", address="7 Sample Street", father="Parent Sample", dob="1985-02-03", nationality="Indian", occupation="Business")
    put(c, made, cid, "capital", "2020-05-01", rows=[{"cls": "Equity", "face": 10, "shares": 20000}])
    put(c, made, cid, "allot", "2020-05-01", how="subscribed", cls="Equity", lines=[{"to": i, "shares": 5000} for i in (a, b)])
    for i in (a, b):
        put(c, made, cid, "director_in", "2020-05-01", who=i, post="Director")
    return {**made, "a": a, "b": b, "n": n}


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def gone(c, w, url, who, body=None):  # noqa: F811
    return c.request("DELETE", url, headers=w[who], json=body)


def may(c, w, url):  # noqa: F811
    """The same three answers the page shows: for staff, for the one who approves, and for a Super Admin."""
    return [ok(c.get(url, headers=w[x]))["delete"]["may"] for x in ("see", "make", "okay", "admin")]


def record(c, w):  # noqa: F811
    return ok(c.get(f"/api/roc/clients/{w['co']}", headers=w["see"]))


def transfer(c, w):  # noqa: F811
    i = ok(c.post(f"/api/roc/clients/{w['co']}/transfers", headers=w["make"]))["id"]
    url = f"/api/roc/transfers/{i}"
    ok(c.put(url, headers=w["make"], json={**ok(c.get(url, headers=w["see"]))["deal"], "giver": w["a"], "to": w["n"], "shares": 100, "price": 100, "sh4_date": ago(20), "sh4_received": ago(18), "offer": "no", "abroad": "no"}))
    mid = ok(c.post(f"{url}/meeting", headers=w["make"], json={"on": ago(5)}))["meeting"]
    return url, mid


def decide(c, w, url, mid, part="decide"):  # noqa: F811
    fill(c, w, mid)
    ok(c.post(f"{url}/{part}", headers=w["admin"], json={"really": True}))


def test_a_transfer(c, w):  # noqa: F811
    url, mid = transfer(c, w)
    assert may(c, w, url) == [False, True, True, True] and gone(c, w, url, "see").status_code == 403
    ok(gone(c, w, url, "make"))  # not decided: staff delete it, and no reason is asked for
    assert ok(c.get(f"/api/roc/meetings/{mid}", headers=w["see"]))["data"]["items"] and not any(x["work"] for x in ok(c.get(f"/api/roc/meetings/{mid}", headers=w["see"]))["data"]["items"])
    # decided, and the certificates not given yet: the one who approves, with a reason
    url, mid = transfer(c, w)
    decide(c, w, url, mid)
    assert may(c, w, url) == [False, False, True, True] and gone(c, w, url, "make", WHY).status_code == 403 and gone(c, w, url, "okay").status_code == 400
    d = ok(c.get(url, headers=w["see"]))
    told, event = d["meeting"]["told"], d["event"]
    assert "Nisha Sample" in told["resolution"] and record(c, w)["holders"] == 3
    ok(gone(c, w, url, "okay", WHY))
    r = record(c, w)
    e = next(x for x in r["events"] if x["id"] == event)
    assert r["holders"] == 2 and e["cancelled_at"] and WHY["reason"] in str(e) and c.get(url, headers=w["see"]).status_code == 404
    m = ok(c.get(f"/api/roc/meetings/{mid}", headers=w["see"]))
    assert m["held"] and any(x["key"] == "own" and x["resolution"] == told["resolution"] and x["minutes"] == told["minutes"] for x in m["data"]["items"]) and not any(x["work"] for x in m["data"]["items"])
    # done: locked for everyone but the Super Admin
    url, mid = transfer(c, w)
    decide(c, w, url, mid)
    event = ok(c.get(url, headers=w["see"]))["event"]
    fid = ok(c.post(f"{url}/files/sh4", headers=w["make"], files={"file": ("x.pdf", PDF, "application/pdf")}))["id"]
    mark = f"/api/roc/clients/{w['co']}/done"
    ok(c.put(mark, headers=w["make"], json={"key": f"certs:{event}", "on": str(TODAY)}))
    assert may(c, w, url) == [False, False, False, True] and next(x for x in ok(c.get("/api/roc/transfers", headers=w["okay"]))["transfers"] if x["id"] == int(url.split("/")[-1]))["delete"] == {"done": True, "may": False, "reason": True}
    for who in ("make", "okay"):
        for got in (gone(c, w, url, who, WHY), gone(c, w, f"{mark}/certs:{event}", who), c.post(f"{url}/undo", headers=w[who], json=WHY), c.put(mark, headers=w[who], json={"key": f"certs:{event}", "on": ago(1)}), gone(c, w, f"/api/roc/files/{fid}", who), c.post(f"/api/roc/events/{event}/cancel", headers=w[who], json=WHY)):
            assert got.status_code == 403
    assert DONE in gone(c, w, url, "okay", WHY).json()["detail"] and gone(c, w, url, "admin", {"reason": " "}).status_code == 400
    ok(gone(c, w, url, "admin", WHY))
    r = record(c, w)
    assert r["holders"] == 2 and not any(x["key"] == f"certs:{event}" for x in r["dues"]) and c.get(f"/api/roc/files/{fid}", headers=w["admin"]).status_code == 404


def test_an_appointment(c, w):  # noqa: F811
    i = ok(c.post(f"/api/roc/clients/{w['co']}/appointments", headers=w["make"]))["id"]
    url = f"/api/roc/appointments/{i}"
    ok(c.put(url, headers=w["make"], json={**ok(c.get(url, headers=w["see"]))["seat"], "who": w["n"], "article": "15", "clearance": "no", "dir2_on": ago(50), "dir8_on": ago(50)}))
    bid = ok(c.post(f"{url}/board/meeting", headers=w["make"], json={"on": ago(45)}))["meeting"]
    gid = ok(c.post(f"{url}/general/meeting", headers=w["make"], json={"on": ago(15)}))["meeting"]
    decide(c, w, url, bid, "board/decide")
    assert may(c, w, url) == [False, False, True, True]
    decide(c, w, url, gid, "general/decide")
    event = int(ok(c.get(url, headers=w["see"]))["forms"][0]["key"].split(":")[1])
    assert len([x for x in record(c, w)["directors"] if not x.get("to")]) == 3
    ok(c.put(f"/api/roc/clients/{w['co']}/done", headers=w["make"], json={"key": f"dir12:{event}", "on": str(TODAY), "srn": "ZZ1"}))
    assert may(c, w, url) == [False, False, False, True]  # one form is filed, so it is locked
    assert c.post(f"{url}/general/undo", headers=w["okay"], json=WHY).status_code == 403
    assert gone(c, w, url, "okay", WHY).status_code == 403 and gone(c, w, f"/api/roc/meetings/{bid}", "admin", WHY).status_code == 409
    ok(gone(c, w, url, "admin", WHY))
    r = record(c, w)
    assert len([x for x in r["directors"] if not x.get("to")]) == 2 and not any(x["rule"] == "dir12" and x["state"] == "done" for x in r["dues"])
    for m in (bid, gid):
        assert ok(c.get(f"/api/roc/meetings/{m}", headers=w["see"]))["held"] and c.get(f"/api/roc/meetings/{m}/papers/m{m}-minutes.pdf", headers=w["see"]).status_code == 200
    # a meeting held: the one who approves; with signed minutes only the Super Admin
    url = f"/api/roc/meetings/{bid}"
    assert may(c, w, url) == [False, False, True, True]
    fid = ok(c.post(f"{url}/files", headers=w["make"], files={"file": ("x.pdf", PDF, "application/pdf")}))["id"]
    event = ok(c.get(url, headers=w["see"]))
    assert may(c, w, url) == [False, False, False, True] and gone(c, w, f"/api/roc/files/{fid}", "okay").status_code == 403 and gone(c, w, url, "okay", WHY).status_code == 403
    eid = next(x["id"] for x in record(c, w)["events"] if x["kind"] == "meeting" and x["on"] == event["on"])
    assert c.post(f"/api/roc/events/{eid}/cancel", headers=w["okay"], json=WHY).status_code == 403
    before = len(record(c, w)["meetings"])
    ok(gone(c, w, url, "admin", WHY))
    assert len(record(c, w)["meetings"]) == before - 1 and c.get(url, headers=w["see"]).status_code == 404


def test_a_year(c, w):  # noqa: F811
    y = TODAY.year - (TODAY.month < 4) - 1
    fy = f"{y}-{(y + 1) % 100:02d}"
    url, mark = f"/api/roc/clients/{w['co']}/years/{fy}", f"/api/roc/clients/{w['co']}/done"
    held = len(record(c, w)["meetings"])
    assert gone(c, w, url, "make").status_code == 404 and ok(c.get(url, headers=w["make"]))["delete"]["any"] is False
    row = lambda who: next(x for x in ok(c.get(f"/api/roc/compliances?fy={fy}", headers=w[who]))["companies"] if x["id"] == w["co"])  # noqa: E731
    mid = ok(c.post(f"{url}/meetings", headers=w["make"], json={"type": "Board", "on": str(date(y + 1, 5, 20)), "accounts": True}))["id"]
    assert may(c, w, url) == [False, True, True, True]
    ok(gone(c, w, url, "make"))
    assert c.get(f"/api/roc/meetings/{mid}", headers=w["see"]).status_code == 404 and row("make")["delete"]["any"] is False
    # signed papers: the one who approves, with a reason
    add = lambda: ok(c.post(f"{url}/files/report", headers=w["make"], files={"file": ("x.pdf", PDF, "application/pdf")}))["id"]  # noqa: E731
    add()
    assert may(c, w, url) == [False, False, True, True] and gone(c, w, url, "okay").status_code == 400
    ok(gone(c, w, url, "okay", WHY))
    # filed: the Super Admin
    fid = add()
    ok(c.put(mark, headers=w["make"], json={"key": f"mgt7:{fy}", "on": str(TODAY), "srn": "ZZ1"}))
    assert may(c, w, url) == [False, False, False, True] and row("okay")["delete"]["done"] and not row("okay")["delete"]["may"] and row("admin")["delete"]["may"]
    for who in ("make", "okay"):
        assert {gone(c, w, x, who, WHY).status_code for x in (url, f"{mark}/mgt7:{fy}", f"/api/roc/files/{fid}")} == {403}
    ok(gone(c, w, url, "admin", WHY))
    assert row("see")["forms"] and not any(x["done"] for x in ok(c.get(url, headers=w["see"]))["forms"].values()) and len(record(c, w)["meetings"]) == held
