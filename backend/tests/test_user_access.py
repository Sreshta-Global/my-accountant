"""The tracker's list of who opens which client, and switching off or deleting a user."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from test_portal import _h, _staff

PW = "Something-1234"
A, B = "ACCES1234A", "ACCES1234B"


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as cl:
        yield cl


@pytest.fixture(scope="module")
def w(c):
    admin = _staff(c, "admin@sreshta.local")
    ids = {}
    for n in ("asha", "bala", "newhand", "outsider"):
        ids[n] = c.post("/api/admin/users", headers=admin, json={"name": n.title(), "email": f"{n}@access.test", "password": PW}).json()["id"]
    co = {}
    for n, pan in (("a", A), ("b", B), ("own", None)):
        co[n] = c.post("/api/admin/clients", headers=admin, json={"name": f"Access {n}", "pan": pan}).json()["id"]
    return {"admin": admin, "ids": ids, "co": co, "key": _h(c.post("/api/admin/tracker/key", headers=admin).json()["key"])}


def login(c, name):
    return c.post("/api/auth/login", json={"email": f"{name}@access.test", "password": PW})


def sees(c, name):
    me = c.get("/api/auth/me", headers=_h(login(c, name).json()["token"])).json()
    return {x["name"]: x["permissions"] for x in me["clients"] if x["name"].startswith("Access")}


def person(name, clients=None, **kw):
    return {"email": f"{name}@access.test", "super_admin": False, "is_active": True, "clients": clients or {}, **kw}


def send(c, w, *people):
    r = c.put("/api/tracker/access", headers=w["key"], json={"people": list(people), "pans": [A, B]})
    assert r.status_code == 200, r.text
    return r.json()


def user(c, w, name):
    return next(u for u in c.get("/api/admin/users", headers=w["admin"]).json() if u["id"] == w["ids"][name])


def test_the_list_rules_who_is_in_both(c, w):
    level = ["reco:view", "reco:prepare", "reco:approve"]
    for n in ("a", "own"):
        assert c.put(f"/api/admin/users/{w['ids']['asha']}/grants", headers=w["admin"], json={"client_id": w["co"][n], "permissions": level}).status_code == 200
    got = c.get("/api/tracker/access", headers=w["key"]).json()
    asha = next(p for p in got["people"] if p["email"] == "asha@access.test")
    assert {x["name"]: x["level"] for x in asha["clients"]} == {"Access a": "full", "Access own": "full"} and not asha["firm_admin"]

    assert not send(c, w, person("Asha", {B: "prepare"}), person("nobody", {A: "full"}))["kept_admin"]
    mine = sees(c, "asha")
    assert set(mine) == {"Access b", "Access own"}                       # what isn't in the tracker stays as set here
    assert "bills:prepare" in mine["Access b"] and "bills:post" not in mine["Access b"] and "admin:view" not in mine["Access b"]
    send(c, w, person("asha", {A: "full", B: "full"}))
    assert "bills:post" in sees(c, "asha")["Access a"]

    r = c.put(f"/api/admin/users/{w['ids']['asha']}/grants", headers=w["admin"], json={"client_id": w["co"]["a"], "permissions": []})
    assert r.status_code == 409 and "Work Tracker" in r.json()["detail"]
    assert c.put(f"/api/admin/users/{w['ids']['asha']}/grants", headers=w["admin"], json={"client_id": w["co"]["own"], "permissions": []}).status_code == 200
    assert c.put(f"/api/admin/users/{w['ids']['outsider']}/grants", headers=w["admin"], json={"client_id": w["co"]["a"], "permissions": level}).status_code == 200
    assert user(c, w, "asha")["from_tracker"] and not user(c, w, "outsider")["from_tracker"]


def test_role_and_switching_off_follow(c, w):
    send(c, w, person("asha", {A: "prepare"}, is_active=False), person("bala", super_admin=True))
    assert login(c, "asha").status_code != 200
    assert user(c, w, "bala")["role"] == "firm_admin"
    assert c.patch(f"/api/admin/users/{w['ids']['bala']}", headers=w["admin"], json={"role": "member"}).status_code == 409
    assert c.patch(f"/api/admin/users/{w['ids']['bala']}", headers=w["admin"], json={"designation": "Partner"}).status_code == 200
    send(c, w, person("asha", {A: "prepare"}), person("bala"))
    assert user(c, w, "bala")["role"] == "member" and set(sees(c, "asha")) == {"Access a"} and sees(c, "bala") == {}


def test_the_firm_keeps_an_admin(c, w):
    everyone = [{"email": u["email"], "super_admin": False, "is_active": False, "clients": {}} for u in c.get("/api/admin/users", headers=w["admin"]).json()
                if u["role"] == "firm_admin"]
    assert send(c, w, *everyone)["kept_admin"]
    assert c.get("/api/admin/users", headers=w["admin"]).status_code == 200


def test_writes_only_what_differs_and_stops(c, w):
    log = lambda: len([e for e in c.get("/api/audit?limit=500", headers=w["admin"]).json()["events"] if "grants.set" in e["action"]])  # noqa: E731
    people = [person("asha", {A: "prepare"})]
    send(c, w, *people)
    n = log()
    send(c, w, *people)
    assert log() == n
    assert c.delete("/api/tracker/access", headers=w["key"]).status_code == 200
    assert not user(c, w, "asha")["from_tracker"] and set(sees(c, "asha")) == {"Access a"}
    assert c.put(f"/api/admin/users/{w['ids']['asha']}/grants", headers=w["admin"], json={"client_id": w["co"]["a"], "permissions": []}).status_code == 200


def test_switch_off_and_delete(c, w):
    at = lambda n: f"/api/admin/users/{w['ids'][n]}"  # noqa: E731
    assert c.patch(at("bala"), headers=w["admin"], json={"is_active": False}).status_code == 200
    assert login(c, "bala").status_code != 200
    c.patch(at("bala"), headers=w["admin"], json={"is_active": True})
    assert login(c, "bala").status_code == 200

    me = next(u["id"] for u in c.get("/api/admin/users", headers=w["admin"]).json() if u["email"] == "admin@sreshta.local")
    assert c.delete(f"/api/admin/users/{me}", headers=w["admin"]).status_code == 409
    assert c.patch(f"/api/admin/users/{me}", headers=w["admin"], json={"is_active": False}).status_code == 409
    assert c.delete(at("newhand"), headers=_h(login(c, "outsider").json()["token"])).status_code == 403

    c.put(at("newhand") + "/grants", headers=w["admin"], json={"client_id": w["co"]["a"], "permissions": ["reco:view"]})
    login(c, "newhand")                                                  # signing in is not work
    assert c.delete(at("newhand"), headers=w["admin"]).status_code == 200
    assert login(c, "newhand").status_code != 200
    assert c.delete(at("newhand"), headers=w["admin"]).status_code == 404

    c.patch(at("bala"), headers=w["admin"], json={"role": "firm_admin"})
    bala = _h(login(c, "bala").json()["token"])
    assert c.post("/api/admin/tracker/key", headers=bala).status_code == 200
    r = c.delete(at("bala"), headers=w["admin"])
    assert r.status_code == 409 and "Switch off" in r.json()["detail"] and user(c, w, "bala")["role"] == "firm_admin"
