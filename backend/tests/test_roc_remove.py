"""ROC > Company record: a director or a shareholder recorded by mistake is deleted by a Super Admin. Made-up people."""

import pytest

from tests.test_roc import c, login, put  # noqa: F401
from tests.test_roc_call import ok


@pytest.fixture(scope="module")
def w(c):  # noqa: F811
    h = login(c, "admin@sreshta.local")
    cid = ok(c.post("/api/admin/clients", headers=h, json={"name": "Remove Mills Private Limited"}))["id"]
    uid = ok(c.post("/api/admin/users", headers=h, json={"name": "Remover", "email": "make@remove.test", "password": "Something-1234"}))["id"]
    ok(c.put(f"/api/admin/users/{uid}/grants", headers=h, json={"client_id": cid, "permissions": ["bills:view", "bills:prepare", "bills:approve"]}))
    made = {"admin": h, "co": cid, "at": f"/api/roc/clients/{cid}", "make": {"Authorization": "Bearer " + ok(c.post("/api/auth/login", json={"email": "make@remove.test", "password": "Something-1234"}))["token"]}}
    ok(c.put(made["at"], headers=h, json={"type": "private_company", "small": True, "cin": "U10790KA2021PTC000066", "incorporated": "2021-06-01", "roc": "Bengaluru", "office": "1 Sample Street, Bengaluru"}))
    for n in ("Asha", "Kiran", "Ravi", "Tara"):
        made[n] = ok(c.post(f"{made['at']}/people", headers=h, json={"name": f"{n} Sample"}))["id"]
    put(c, made, cid, "capital", "2021-06-01", rows=[{"cls": "Equity", "face": 10, "shares": 50000}])
    put(c, made, cid, "allot", "2021-06-01", how="subscribed", cls="Equity", lines=[{"to": made["Asha"], "shares": 6000}, {"to": made["Kiran"], "shares": 4000}])
    return made


def holders(c, w):  # noqa: F811
    x = c.get(f"{w['at']}/lists/holders", headers=w["make"]).json()
    return {r[1].split()[0]: (r[4], r[5]) for r in x["rows"]}, x["who"]


def drop(c, w, what, who, h="admin", reason="Typed by mistake"):  # noqa: F811
    return c.request("DELETE", f"{w['at']}/remove/{what}/{w[who]}", headers=w[h], json={"reason": reason})


def test_a_director_goes_with_every_entry(c, w):  # noqa: F811
    put(c, w, w["co"], "director_in", "2021-06-01", who=w["Asha"], post="Director")
    put(c, w, w["co"], "director_in", "2022-06-01", who=w["Asha"], post="Managing Director")
    put(c, w, w["co"], "director_in", "2021-06-01", who=w["Kiran"], post="Director")
    r = drop(c, w, "directors", "Asha", "make")
    assert r.status_code == 403 and "reporting partner" in r.json()["detail"] and c.get(f"{w['at']}/remove/directors/{w['Asha']}", headers=w["make"]).status_code == 403
    assert len(ok(c.get(f"{w['at']}/remove/directors/{w['Asha']}", headers=w["admin"]))["entries"]) == 2
    assert drop(c, w, "directors", "Asha", reason="  x ").status_code == 400 and drop(c, w, "directors", "Ravi").status_code == 404
    ok(drop(c, w, "directors", "Asha"))
    now = c.get(w["at"], headers=w["make"]).json()
    assert [x["who"] for x in now["directors"]] == [w["Kiran"]] and [e["cancel_reason"] for e in now["events"] if e["cancelled_at"]] == ["Typed by mistake"] * 2
    assert set(holders(c, w)[0]) == {"Asha", "Kiran"}  # still a shareholder
    put(c, w, w["co"], "director_in", "2021-06-01", who=w["Asha"], post="Director")  # can be entered again


def test_a_shareholder_goes_and_the_others_stay(c, w):  # noqa: F811
    was, ids = holders(c, w)
    assert ids == [w["Asha"], w["Kiran"]]
    put(c, w, w["co"], "transfer", "2022-04-01", how="transfer", cls="Equity", giver=w["Asha"], to=w["Ravi"], shares=1000, price=10000)
    r = drop(c, w, "holders", "Asha")
    assert r.status_code == 409 and "gave shares to Ravi Sample" in r.json()["detail"]
    ok(drop(c, w, "holders", "Ravi"))  # the shares go back to the one who gave them
    assert holders(c, w)[0] == was
    look = ok(c.get(f"{w['at']}/remove/holders/{w['Kiran']}", headers=w["admin"]))["entries"]
    assert len(look) == 1 and "others" in look[0]["more"]
    ok(drop(c, w, "holders", "Kiran"))
    assert holders(c, w)[0] == {"Asha": was["Asha"]}  # the same numbers as before
    now = c.get(w["at"], headers=w["make"]).json()
    allots = [e for e in now["events"] if e["kind"] == "allot"]
    assert sorted((bool(e["cancelled_at"]), len(e["data"]["lines"])) for e in allots) == [(False, 1), (True, 2)]
    ok(drop(c, w, "holders", "Asha"))
    assert holders(c, w)[0] == {}
    put(c, w, w["co"], "allot", "2021-06-01", how="subscribed", cls="Equity", lines=[{"to": w["Tara"], "shares": 10000}])
    assert list(holders(c, w)[0]) == ["Tara"]
