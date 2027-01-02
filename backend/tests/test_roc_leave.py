"""ROC > Compliances > Retirement of directors: a resignation, a removal by the members, a death, and the other cases. Made-up names."""

import io
import zipfile
from datetime import date, timedelta

import pytest

from app.roc import leaving as lv
from app.roc import paper as pp
from app.roc import yearly as yr
from tests.test_roc import START, c, login, person, put, text  # noqa: F401
from tests.test_roc_work import PDF, ago, fill


@pytest.fixture(scope="module")
def w(c):  # noqa: F811
    h = login(c, "admin@sreshta.local")
    cid = c.post("/api/admin/clients", headers=h, json={"name": "Leave Foods Private Limited"}).json()["id"]
    made = {"admin": h, "co": cid}
    for who, can in (("see", ["bills:view"]), ("make", ["bills:view", "bills:prepare"]), ("okay", ["bills:view", "bills:prepare", "bills:approve"])):
        uid = c.post("/api/admin/users", headers=h, json={"name": who, "email": f"{who}@leave.test", "password": "Something-1234"}).json()["id"]
        assert c.put(f"/api/admin/users/{uid}/grants", headers=h, json={"client_id": cid, "permissions": can}).status_code == 200
        made[who] = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": f"{who}@leave.test", "password": "Something-1234"}).json()["token"]}
    assert c.put(f"/api/roc/clients/{cid}", headers=h, json=START).status_code == 200
    made |= {n[0].lower(): person(c, h, cid, f"{n} Sample", din=d, father="Parent Sample", address="2 Sample Street", nationality="Indian") for n, d in (("Asha", "00000001"), ("Bala", "00000002"), ("Chitra", "00000003"), ("Dev", "00000004"), ("Esha", "00000005"))}
    put(c, made, cid, "capital", "2020-05-01", rows=[{"cls": "Equity", "face": 10, "shares": 20000}])
    put(c, made, cid, "allot", "2020-05-01", how="subscribed", cls="Equity", lines=[{"to": made[i], "shares": 4000} for i in "abc"])
    for i in "abcde":
        put(c, made, cid, "director_in", "2020-05-01", who=made[i], post="Managing Director" if i == "e" else "Director")
    return made


def tools(c, w):  # noqa: F811
    ok = lambda r: (r.status_code == 200 or pytest.fail(r.text)) and r.json()  # noqa: E731
    new = lambda: ok(c.post(f"/api/roc/clients/{w['co']}/leavings", headers=w["make"]))["id"]  # noqa: E731
    get = lambda i: ok(c.get(f"/api/roc/leavings/{i}", headers=w["see"]))  # noqa: E731
    save = lambda i, **x: c.put(f"/api/roc/leavings/{i}", headers=w["make"], json={**get(i)["seat"], **x})  # noqa: E731
    post = lambda i, what, who="make", **x: c.post(f"/api/roc/leavings/{i}/{what}", headers=w[who], json=x)  # noqa: E731
    return ok, new, get, save, post


def paper(c, w, i, key):  # noqa: F811
    r = c.get(f"/api/roc/leavings/{i}/papers/{key}.pdf", headers=w["see"])
    assert r.status_code == 200, r.text
    return text(r.content)


def record(c, w):  # noqa: F811
    return c.get(f"/api/roc/clients/{w['co']}", headers=w["see"]).json()


def sitting(c, w):  # noqa: F811
    return {d["who"]: d["post"] for d in record(c, w)["directors"] if not d.get("to")}


def test_a_director_resigns(c, w):  # noqa: F811
    ok, new, get, save, post = tools(c, w)
    assert c.post(f"/api/roc/clients/{w['co']}/leavings", headers=w["see"]).status_code == 403
    i = new()
    assert get(i)["state"]["text"] == "Who leaves, and why"
    assert save(i, who=w["b"], received_on=str(date.today() + timedelta(days=1))).status_code == 400
    ok(save(i, who=w["b"], by=w["a"], letter_on=ago(40), received_on=ago(40), ends=ago(25), reason="Other work", bank="yes", portals="no", guarantee="None", loan="None"))
    assert "with effect from the close of " + yr.day(date.today() - timedelta(days=25)) in paper(c, w, i, "letter") and "will be placed before the Board" in paper(c, w, i, "receipt")
    assert post(i, "board/meeting", on=ago(45)).status_code == 400  # before the letter came
    mid = ok(post(i, "board/meeting", on=ago(25)))["meeting"]
    d = get(i)
    assert d["board"]["extra"] == ["Signing at the bank and on the portals"] and "noted under section 168" in d["board"]["told"]["resolution"] and "operate the bank accounts of the Company ends" in d["board"]["told"]["resolution"] + str(c.get(f"/api/roc/meetings/{mid}", headers=w["see"]).json()["told"])
    ok(save(i, bank="no"))
    assert get(i)["board"]["extra"] == []
    ok(save(i, bank="yes"))
    fill(c, w, mid)
    assert post(i, "board/decide", really=True).status_code == 403
    ok(post(i, "board/decide", "okay", really=True))
    d = get(i)
    assert d["marks"] == {"board": "passed", "entry": "passed"} and w["b"] not in sitting(c, w) and d["locked"] and save(i, reason="x").status_code == 403
    row = next(x for x in record(c, w)["directors"] if x["who"] == w["b"])
    assert row["to"] == ago(25) and row["reason"] == "Resignation"
    f = d["forms"][0]
    assert f["by"] == ago(10) and ["Letter received on", yr.day(date.today() - timedelta(days=40))] in f["rows"] and d["forms"][1]["title"].startswith("Form DIR-11") and any("was due by" in x["text"] for x in d["checks"])
    m = c.get(f"/api/roc/meetings/{mid}", headers=w["see"]).json()
    assert not any("list of Directors is not the same" in x["text"] for x in m["checks"])  # the last day in office counts
    assert "section 168(2)" not in paper(c, w, i, "end") and "Form DIR-11" in paper(c, w, i, "end") and "ceased to be a Director" in paper(c, w, i, "line") and "Cessation" in paper(c, w, i, "dir12") and "Resignation" in paper(c, w, i, "entry")
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/roc/leavings/{i}/papers.zip", headers=w["see"]).content))
    assert {"After the office ends/DIR-12.xlsx", "From the Director/Letter of resignation.pdf"} <= set(z.namelist()) and any("Extract" in n for n in z.namelist())
    # undo of the entry, and entering it again
    assert post(i, "entry/undo", "admin", reason="Wrong day").status_code == 200 and w["b"] in sitting(c, w)
    assert get(i)["cancelled"] == "Wrong day" and get(i)["marks"] == {"board": "passed"}
    ok(post(i, "enter", "okay", really=True))
    # the form, what is open, and the lock
    key = get(i)["forms"][0]["key"]
    ok(c.put(f"/api/roc/clients/{w['co']}/done", headers=w["make"], json={"key": key, "on": ago(0), "srn": "AB1234567"}))
    assert get(i)["delete"] == {"done": True, "may": False, "reason": True}
    ok(c.put(f"/api/roc/leavings/{i}/settle", headers=w["make"], json={"done": ["bank", "handover"]}))
    assert c.put(f"/api/roc/leavings/{i}/settle", headers=w["okay"], json={"done": []}).status_code == 403
    ok(c.post(f"/api/roc/leavings/{i}/files/letter", headers=w["make"], files={"file": ("letter.pdf", PDF, "application/pdf")}))
    d = get(i)
    assert d["state"]["text"] == "Finished" and all(s["done"] for s in d["steps"])
    assert c.request("DELETE", f"/api/roc/leavings/{i}", headers=w["okay"], json={"reason": "not needed"}).status_code == 403
    ok(c.request("DELETE", f"/api/roc/leavings/{i}", headers=w["admin"], json={"reason": "Made for a test"}))
    assert w["b"] in sitting(c, w)
    m = c.get(f"/api/roc/meetings/{mid}", headers=w["see"]).json()
    assert any("Resignation of Bala Sample" in x["title"] for x in m["told"])  # held, so the minutes keep their words


def test_removal_by_the_members(c, w):  # noqa: F811
    ok, new, get, save, post = tools(c, w)
    i = new()
    ok(save(i, how="removal", who=w["c"], by=w["a"], member=w["b"], letter_on=ago(50), received_on=ago(50), copy_on=ago(49), reply="no", reason="Did not do the work", bank="no", portals="no", guarantee="None", loan="None"))
    assert "33.33% of the voting power" in paper(c, w, i, "notice") and "right to be heard" in paper(c, w, i, "copy")
    r = post(i, "general/meeting", on=ago(40))
    assert r.status_code == 400 and "14 clear days" in r.text
    bid = ok(post(i, "board/meeting", on=ago(48)))["meeting"]
    gid = ok(post(i, "general/meeting", on=ago(20)))["meeting"]
    d = get(i)
    assert "special notice is noted" in d["board"]["extra"][0] or d["board"]["extra"] == ["Special notice to remove a Director, and calling a meeting of the members"]
    assert "removed from the office of Director" in d["general"]["told"]["resolution"] and d["general"]["kind"] == "ordinary" and len(d["voters"]) == 3
    assert any("33.33% of the shares" in x["text"] and x["ok"] for x in d["checks"])
    fill(c, w, bid)
    fill(c, w, gid)
    assert post(i, "general/decide", "okay", really=True).status_code == 400  # not heard
    assert post(i, "general/decide", "okay", really=True, heard=True, against=[w["a"], w["c"]]).status_code == 400  # more against
    ok(post(i, "general/decide", "okay", really=True, heard=True, against=[w["c"]]))
    assert w["c"] not in sitting(c, w)
    d = get(i)
    assert d["general"]["result"] == "majority" and d["marks"] == {"general": "passed", "entry": "passed"}
    lines = str(c.get(f"/api/roc/meetings/{gid}/text", headers=w["see"]).json())
    assert "8,000 shares. Votes against: 1, 4,000 shares" in lines and "opportunity to be heard" in lines
    # the Board can't take a removed Director back
    s = ok(c.post(f"/api/roc/clients/{w['co']}/appointments", headers=w["make"]))["id"]
    seat = ok(c.get(f"/api/roc/appointments/{s}", headers=w["see"]))["seat"]
    ok(c.put(f"/api/roc/appointments/{s}", headers=w["make"], json={**seat, "who": w["c"]}))
    assert any("can't appoint a removed Director again" in x["text"] and x["ok"] is False for x in ok(c.get(f"/api/roc/appointments/{s}", headers=w["see"]))["checks"])
    ok(c.delete(f"/api/roc/appointments/{s}", headers=w["make"]))
    assert post(i, "entry/undo", "admin", reason="Mistake").status_code == 409
    ok(post(i, "general/undo", "admin", reason="Recorded by mistake"))
    assert w["c"] in sitting(c, w) and get(i)["marks"] == {}


def test_death_needs_no_meeting_and_md_steps_down(c, w):  # noqa: F811
    ok, new, get, save, post = tools(c, w)
    i = new()
    ok(save(i, how="death", who=w["d"], by=w["a"], ends=ago(10)))
    assert post(i, "enter", really=True).status_code == 403
    ok(post(i, "enter", "okay", really=True))
    d = get(i)
    assert w["d"] not in sitting(c, w) and d["forms"][0]["by"] == str(date.today() + timedelta(days=20)) and len(d["forms"]) == 1
    assert ["Date of death", yr.day(date.today() - timedelta(days=10))] in d["forms"][0]["rows"] and "end" not in {p["key"] for p in d["papers"]}
    mid = ok(post(i, "board/meeting", on=ago(5)))["meeting"]
    fill(c, w, mid)
    ok(post(i, "board/decide", "okay", really=True))
    assert "deep sorrow" in get(i)["board"]["told"]["resolution"]
    i = new()
    ok(save(i, how="post", who=w["e"], by=w["a"], letter_on=ago(9), received_on=ago(9), ends=ago(4), reason="Studies"))
    assert post(i, "enter", "okay", really=True).status_code == 409
    mid = ok(post(i, "board/meeting", on=ago(6)))["meeting"]
    fill(c, w, mid)
    ok(post(i, "board/decide", "okay", really=True))
    assert sitting(c, w)[w["e"]] == "Director" and "Change in designation" in str(get(i)["forms"][0]["rows"])
    rows = ok(c.get("/api/roc/leavings", headers=w["see"]))["leavings"]
    assert {r["how"] for r in rows} >= {"Death", "Removal by the members"}


def test_every_case_has_its_words(c, w):  # noqa: F811
    ok, new, get, save, post = tools(c, w)
    for how in lv.HOW:
        i = new()
        assert get(i)["words"]["board"]["title"]  # nothing typed yet
        ok(save(i, how=how, who=w["a"], by=w["b"], letter_on=ago(30), received_on=ago(30), ends=ago(3), reason="Sample reason", member=w["b"], copy_on=ago(30), ground="a", since=ago(400), article="20", named_by="Sample Fund"))
        d = get(i)
        for x in d["words"].values():
            assert x is None or (pp.BLANK.sub("", x["title"]) == x["title"] and "RESOLVED THAT" in x["resolution"] and "None" not in x["resolution"])
        assert d["forms"][0]["rows"] and d["steps"] and d["checks"] and "None" not in str(d["forms"][0]["rows"])
        for p in d["papers"]:
            assert p["later"] or paper(c, w, i, p["key"])
        ok(c.delete(f"/api/roc/leavings/{i}", headers=w["make"]))
    i = new()
    ok(save(i, how="rotation", who=w["a"], article="20"))
    assert "AGM" in post(i, "general/meeting", on=ago(3)).text
    ok(c.delete(f"/api/roc/leavings/{i}", headers=w["make"]))
