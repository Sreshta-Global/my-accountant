"""ROC > Compliances > Appointment of directors: an Additional Director made a Director, a Managing Director, and one not appointed. Made-up names."""

import io
import zipfile
from datetime import date, timedelta

import pytest

from app.roc import seats as st
from app.roc import yearly as yr
from tests.test_roc import START, c, login, person, put, text  # noqa: F401
from tests.test_roc_work import ago, fill


@pytest.fixture(scope="module")
def w(c):  # noqa: F811
    h = login(c, "admin@sreshta.local")
    cid = c.post("/api/admin/clients", headers=h, json={"name": "Seat Foods Private Limited"}).json()["id"]
    made = {"admin": h, "co": cid}
    for who, can in (("see", ["bills:view"]), ("make", ["bills:view", "bills:prepare"])):
        uid = c.post("/api/admin/users", headers=h, json={"name": who, "email": f"{who}@seat.test", "password": "Something-1234"}).json()["id"]
        assert c.put(f"/api/admin/users/{uid}/grants", headers=h, json={"client_id": cid, "permissions": can}).status_code == 200
        made[who] = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": f"{who}@seat.test", "password": "Something-1234"}).json()["token"]}
    assert c.put(f"/api/roc/clients/{cid}", headers=h, json=START).status_code == 200
    a, b = (person(c, h, cid, n, din=d, father="Parent Sample", address="2 Sample Street", occupation="Business") for n, d in (("Asha Sample", "00000001"), ("Bala Sample", "00000002")))
    n = person(c, h, cid, "Nisha Sample", address="7 Sample Street", father="Parent Sample", dob="1985-02-03", nationality="Indian", occupation="Business")
    put(c, made, cid, "capital", "2020-05-01", rows=[{"cls": "Equity", "face": 10, "shares": 20000}])
    assert c.post(f"/api/roc/clients/{cid}/appointments", headers=made["make"]).status_code == 409  # no Director yet
    put(c, made, cid, "allot", "2020-05-01", how="subscribed", cls="Equity", lines=[{"to": i, "shares": 5000} for i in (a, b)])
    for i in (a, b):
        put(c, made, cid, "director_in", "2020-05-01", who=i, post="Director")
    return {**made, "a": a, "b": b, "n": n}


def tools(c, w):  # noqa: F811
    ok = lambda r: (r.status_code == 200 or pytest.fail(r.text)) and r.json()  # noqa: E731
    new = lambda: ok(c.post(f"/api/roc/clients/{w['co']}/appointments", headers=w["make"]))["id"]  # noqa: E731
    get = lambda i: ok(c.get(f"/api/roc/appointments/{i}", headers=w["see"]))  # noqa: E731
    save = lambda i, **x: c.put(f"/api/roc/appointments/{i}", headers=w["make"], json={**get(i)["seat"], **x})  # noqa: E731
    post = lambda i, what, who="make", **x: c.post(f"/api/roc/appointments/{i}/{what}", headers=w[who], json=x)  # noqa: E731
    return ok, new, get, save, post


def paper(c, w, i, key):  # noqa: F811
    r = c.get(f"/api/roc/appointments/{i}/papers/{key}.pdf", headers=w["see"])
    assert r.status_code == 200, r.text
    return text(r.content)


def sitting(c, w):  # noqa: F811
    return {d["who"]: d["post"] for d in c.get(f"/api/roc/clients/{w['co']}", headers=w["see"]).json()["directors"] if not d.get("to")}


def test_an_additional_director_becomes_a_director(c, w):  # noqa: F811
    ok, new, get, save, post = tools(c, w)
    assert c.post(f"/api/roc/clients/{w['co']}/appointments", headers=w["see"]).status_code == 403
    i = new()
    assert get(i)["seat"]["by"] in (w["a"], w["b"]) and get(i)["state"]["text"] == "Who, and which post"
    ok(save(i, who=w["n"], article="15", why="Nisha Sample has 15 years of experience.", firms=[{"name": "Sample Exports Private Limited", "director": True, "nature": "Member", "holding": "20%", "since": "2022-06-10"}], clearance="no", category="Professional", dir2_on=ago(50), dir8_on=ago(50)))
    d = get(i)
    assert d["seat"]["article"] == "article 15 of the articles of association" and any("No DIN yet" in x["text"] for x in d["checks"]) and "din" in {p["key"] for p in d["papers"]} and "proposes to appoint Nisha Sample" in paper(c, w, i, "din")
    who = next(p for p in d["people"] if p["id"] == w["n"])
    ok(c.put(f"/api/roc/people/{w['n']}", headers=w["make"], json={**who, "folio": "", "din": "00000004", "dob": "1985-02-03", "nominee_on": None}))
    assert save(i, dir2_on=str(date.today() + timedelta(days=2))).status_code == 400
    assert post(i, "board/meeting", on=ago(60)).status_code == 400  # before the consent
    mid = ok(post(i, "board/meeting", on=ago(45)))["meeting"]
    d = get(i)
    assert "section 161(1)" in d["board"]["told"]["resolution"] and "article 15 of the articles of association of the Company, Nisha Sample (DIN 00000004)" in d["board"]["told"]["resolution"] and d["board"]["extra"] == ["Interest of the new Director"]
    gid = ok(post(i, "general/meeting", on=ago(15)))["meeting"]
    d = get(i)
    assert d["board"]["extra"] == ["Interest of the new Director", "Calling a meeting of the members"] and "Additional Director by the Board of Directors on" in d["general"]["told"]["resolution"] and d["general"]["kind"] == "ordinary"
    assert post(i, "general/decide", "admin", really=True).status_code == 409 and post(i, "board/decide", really=True).status_code == 403 and post(i, "board/decide", "admin", really=False).status_code == 400
    fill(c, w, mid)
    ok(post(i, "board/decide", "admin", really=True))
    d = get(i)
    assert d["marks"] == {"board": "passed"} and d["locked"] and save(i, why="x").status_code == 403 and sitting(c, w)[w["n"]] == "Additional Director"
    room = c.get(f"/api/roc/meetings/{mid}", headers=w["see"]).json()  # the new one was not there as a Director
    assert "Nisha" not in text(c.get(f"/api/roc/meetings/{mid}/papers/m{mid}-attendance.pdf", headers=w["see"]).content) and not [x for x in room["checks"] if x["ok"] is False and "Directors" in x["text"]]
    f = d["forms"][0]
    assert f["by"] == str(date.fromisoformat(ago(45)) + timedelta(days=30)) and ["Designation", "Additional Director"] in f["rows"] and not d["forms"][1]["ready"]
    rec = c.get(f"/api/roc/clients/{w['co']}", headers=w["see"]).json()
    assert any(e["kind"] == "interest" and e["data"]["firm"] == "Sample Exports Private Limited" for e in rec["events"])
    m = c.get(f"/api/roc/meetings/{mid}", headers=w["see"]).json()
    drop = {**m["data"], "items": [y for y in m["data"]["items"] if y["key"] != "appoint"]}
    assert c.put(f"/api/roc/meetings/{mid}", headers=w["admin"], json={"on": m["on"], "data": drop, "why": "Not needed"}).status_code == 409  # decided, so it stays
    assert c.post(f"/api/roc/meetings/{mid}/undo", headers=w["admin"], json={"reason": "by mistake"}).status_code == 409
    fill(c, w, gid)
    ok(post(i, "general/decide", "admin", really=True))
    assert sitting(c, w)[w["n"]] == "Director" and post(i, "board/undo", "admin", reason="by mistake").status_code == 409
    d = get(i)
    assert ["From", "Additional Director"] in d["forms"][1]["rows"] and ["Designation", "Director"] in d["forms"][1]["rows"]
    for x in d["forms"]:
        ok(c.put(f"/api/roc/clients/{w['co']}/done", headers=w["make"], json={"key": x["key"], "on": ago(1), "srn": "AA0000001"}))
    assert post(i, "general/undo", "admin", reason="by mistake").status_code == 409  # filed
    assert "20%" in paper(c, w, i, "mbp1") and "10-06-2022" in paper(c, w, i, "dir8") and "Sample Exports Private Limited: Director and Member" in paper(c, w, i, "dir2") and "Additional Director" in paper(c, w, i, "entry") and "Second form" in paper(c, w, i, "dir12") and "Board of Directors of Seat Foods" in paper(c, w, i, "letter")
    names = zipfile.ZipFile(io.BytesIO(c.get(f"/api/roc/appointments/{i}/papers.zip", headers=w["see"]).content)).namelist()
    assert sum("Extract" in n for n in names) == 4 and "After the appointment/DIR-12.xlsx" in names and sum("Full minutes" in n for n in names) == 4
    ok(c.post(f"/api/roc/appointments/{i}/files/letter", headers=w["make"], files={"file": ("letter.pdf", b"%PDF-1.4 sample", "application/pdf")}))
    row = next(x for x in ok(c.get("/api/roc/appointments", headers=w["see"]))["appointments"] if x["id"] == i)
    assert row["text"] == "Finished" and not row["open"]


def test_managing_director_needs_a_seat_first_and_undo(c, w):  # noqa: F811
    ok, new, get, save, post = tools(c, w)
    i = new()
    ok(save(i, how="md", who=w["a"], years=5, pay="90000"))
    assert save(i, years=6).status_code == 400
    d = get(i)
    assert d["asks"] is None and not d["new"] and {p["key"] for p in d["papers"]} == {"letter", "dir12", "entry"} and post(i, "general/meeting", on=ago(5)).status_code == 400
    mid = ok(post(i, "board/meeting", on=ago(10)))["meeting"]
    m = fill(c, w, mid)
    assert next(y for y in m["data"]["items"] if y["key"] == "appoint")["interested"] == [w["a"]] and "section 196" in get(i)["board"]["told"]["resolution"] and "Rs. 90,000 a month" in get(i)["board"]["told"]["resolution"]
    ok(post(i, "board/decide", "admin", really=True))
    assert sitting(c, w)[w["a"]] == "Managing Director" and ["Reason", "Change in designation"] in get(i)["forms"][0]["rows"]
    ok(post(i, "board/undo", "admin", reason="by mistake"))
    d = get(i)
    assert sitting(c, w)[w["a"]] == "Director" and d["cancelled"] == "by mistake" and d["marks"] == {} and d["board"]["held"]
    ok(c.post(f"/api/roc/meetings/{mid}/undo", headers=w["admin"], json={"reason": "by mistake"}))
    ok(c.delete(f"/api/roc/appointments/{i}", headers=w["make"]))


def test_by_the_members_and_not_appointed(c, w):  # noqa: F811
    ok, new, get, save, post = tools(c, w)
    r = person(c, w["admin"], w["co"], "Ravi Sample", din="00000007")
    i = new()
    ok(save(i, how="members", who=r, dir2_on=ago(40), dir8_on=ago(40)))
    bid = ok(post(i, "board/meeting", on=ago(36)))["meeting"]
    gid = ok(post(i, "general/meeting", on=ago(8)))["meeting"]
    d = get(i)
    assert d["board"]["item"] is None and d["board"]["extra"] == ["Calling a meeting of the members"] and len(d["forms"]) == 1
    fill(c, w, bid)
    ok(c.post(f"/api/roc/meetings/{bid}/held", headers=w["admin"], json={"really": True}))
    fill(c, w, gid)
    ok(post(i, "general/decide", "admin", really=True, passed=False))
    d = get(i)
    assert d["marks"] == {"general": "lost"} and d["state"]["text"] == "Not appointed" and r not in sitting(c, w) and "was not passed" in text(c.get(f"/api/roc/meetings/{gid}/papers/m{gid}-minutes.pdf", headers=w["see"]).content)
    ok(post(i, "general/undo", "admin", reason="it was passed"))
    ok(post(i, "general/decide", "admin", really=True))
    assert sitting(c, w)[r] == "Director" and get(i)["forms"][0]["by"] == str(date.fromisoformat(ago(8)) + timedelta(days=30))


def test_every_kind_has_its_words(c, w):  # noqa: F811
    ok, new, get, save, _ = tools(c, w)
    i = new()
    r = person(c, w["admin"], w["co"], "Lata Sample", din="00000009", dob="1950-01-01")
    for how, part, says in (("vacancy", "board", "section 161(4)"), ("nominee", "board", "section 161(3)"), ("alternate", "board", "section 161(2)"), ("wtd", "general", "section 196(3)"), ("vacancy", "general", "section 161(4)"), ("members", "general", "section 152")):
        ok(save(i, how=how, who=r, place_of=w["b"], left_on=ago(5), left_why="resignation", named_by="Sample Bank", named_on=ago(5)))
        d = get(i)
        assert says in d["words"][part]["resolution"], how
    assert st.agm_by(yr.File("X", "", "", "", True, date(2021, 6, 1), 2026, {}, None, {}, None, None), date(2027, 1, 25)) == date(2027, 9, 30)
    ok(c.delete(f"/api/roc/appointments/{i}", headers=w["make"]))
