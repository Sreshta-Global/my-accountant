"""ROC > Compliances > Private placement: from the offer to the share certificates, the limits, and the money paid back. Made-up names."""

import io
import zipfile
from datetime import date

import pytest

from app.roc import placing as pg
from tests.test_roc import START, c, login, person, put, text  # noqa: F401
from tests.test_roc_work import PDF, ago, fill

WHY = "Wrong in the minutes"


@pytest.fixture(scope="module")
def w(c):  # noqa: F811
    h = login(c, "admin@sreshta.local")
    cid = c.post("/api/admin/clients", headers=h, json={"name": "Place Foods Private Limited"}).json()["id"]
    made = {"admin": h, "co": cid}
    for who, can in (("see", ["bills:view"]), ("make", ["bills:view", "bills:prepare"]), ("okay", ["bills:view", "bills:prepare", "bills:approve"])):
        uid = c.post("/api/admin/users", headers=h, json={"name": who, "email": f"{who}@place.test", "password": "Something-1234"}).json()["id"]
        assert c.put(f"/api/admin/users/{uid}/grants", headers=h, json={"client_id": cid, "permissions": can}).status_code == 200
        made[who] = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": f"{who}@place.test", "password": "Something-1234"}).json()["token"]}
    assert c.put(f"/api/roc/clients/{cid}", headers=h, json=START).status_code == 200
    made |= {n[0].lower(): person(c, h, cid, f"{n} Sample", din=d, father="Parent Sample", address="2 Sample Street", nationality="Indian", pan=f"ABCPA111{len(n)}{n[0]}", email=f"{n.lower()}@example.com", occupation="Business", mobile="9800000000") for n, d in (("Asha", "00000011"), ("Kiran", "00000012"), ("Meena", ""), ("Ravi", ""), ("Tara", ""))}
    put(c, made, cid, "capital", "2020-05-01", rows=[{"cls": "Equity", "face": 10, "shares": 50000}, {"cls": "Preference", "face": 100, "shares": 5000}])
    put(c, made, cid, "allot", "2020-05-01", how="subscribed", cls="Equity", lines=[{"to": made[i], "shares": 5000} for i in "akm"])
    for i in "ak":
        put(c, made, cid, "director_in", "2020-05-01", who=made[i], post="Director")
    return made


def ok(r):
    return (r.status_code == 200 or pytest.fail(r.text)) and r.json()


def tools(c, w):  # noqa: F811
    at = "/api/roc/placements"
    new = lambda: ok(c.post(f"/api/roc/clients/{w['co']}/placements", headers=w["make"]))["id"]  # noqa: E731
    get = lambda i: ok(c.get(f"{at}/{i}", headers=w["see"]))  # noqa: E731
    save = lambda i, who="make", edit_reason=None, **x: c.put(f"{at}/{i}", headers=w[who], json={**get(i)["offer"], **x, "edit_reason": edit_reason})  # noqa: E731
    post = lambda i, what, who="make", **x: c.post(f"{at}/{i}/{what}", headers=w[who], json=x)  # noqa: E731
    rows = lambda i, what, rs, who="make", **x: c.put(f"{at}/{i}/{what}", headers=w[who], json={"rows": rs, **x})  # noqa: E731
    return new, get, save, post, rows


def offer(w, **more):
    return {"lines": [{"who": w["r"], "shares": 3000}, {"who": w["t"], "shares": 2000}], "price": "420", "article": "12", "opens": ago(18), "closes": ago(5), "objects": "a packing machine", "bank": "Sample Bank, account 123", "by": w["a"], "valuer": "Sample Valuers", "valuer_no": "RV-1", "value": "416", "value_on": ago(60), "report_on": ago(50), "method": "net asset value method", **more}


def mark(c, w, i, part, on):  # noqa: F811
    f = next(x for x in ok(c.get(f"/api/roc/placements/{i}", headers=w["see"]))["forms"] if x["part"] == part)
    return ok(c.put(f"/api/roc/clients/{w['co']}/done", headers=w["make"], json={"key": f["key"], "on": on, "srn": "AB1234567"}))


def paper(c, w, i, key):  # noqa: F811
    r = c.get(f"/api/roc/placements/{i}/papers/{key}.pdf", headers=w["see"])
    assert r.status_code == 200, r.text
    return text(r.content)


def to_letters(c, w, i, board=40, general=20):  # noqa: F811
    """Both resolutions, Form MGT-14 and the letters."""
    _, get, _, post, rows = tools(c, w)
    b = ok(post(i, "board/meeting", on=ago(board)))["meeting"]
    g = ok(post(i, "general/meeting", on=ago(general)))["meeting"]
    fill(c, w, b)
    ok(post(i, "board/decide", "okay", really=True))
    fill(c, w, g, notice_on=ago(general + 15))
    ok(post(i, "general/decide", "okay", really=True))
    mark(c, w, i, "general", ago(general - 1))
    ok(rows(i, "sent", [{"who": y["who"], "on": ago(general - 2), "how": "Email"} for y in get(i)["offer"]["lines"]]))
    return b, g


def holds(c, w):  # noqa: F811
    return ok(c.get(f"/api/roc/clients/{w['co']}", headers=w["see"]))


def test_from_the_offer_to_the_certificates(c, w):  # noqa: F811
    new, get, save, post, rows = tools(c, w)
    assert c.post(f"/api/roc/clients/{w['co']}/placements", headers=w["see"]).status_code == 403
    i = new()
    d = get(i)
    assert d["offer"]["cls"] == "Equity" and d["state"]["open"] and d["cash"] and d["unasked"] == len(pg.ASKS) and not any(x["done"] for x in d["steps"])
    assert save(i, lines=[{"who": w["r"], "shares": 1}] * 2).status_code == 400 and save(i, report_on=ago(-2)).status_code == 400
    ok(save(i, **offer(w, price="400")))
    b = post(i, "board/meeting", on=ago(40))
    assert b.status_code == 400 or "lower than the value" in str(get(i)["checks"])
    if b.status_code == 200:
        mid = b.json()["meeting"]
        fill(c, w, mid)
        assert "lower than the value" in post(i, "board/decide", "okay", really=True).json()["detail"]
        ok(c.delete(f"/api/roc/placements/{i}/board/meeting", headers=w["make"]))
    ok(save(i, **offer(w)))
    d = get(i)
    assert d["papers"][0]["left"]  # nothing is made up
    assert d["what"] == "5,000 equity shares" and float(d["total"]) == 2100000 and float(d["stamp"]) == 105
    assert rows(i, "sent", [{"who": w["r"], "on": ago(1)}]).status_code == 409 and post(i, "allot/meeting", on=ago(3)).status_code == 409
    bid = ok(post(i, "board/meeting", on=ago(40)))["meeting"]
    gid = ok(post(i, "general/meeting", on=ago(20)))["meeting"]
    m = ok(c.get(f"/api/roc/meetings/{bid}", headers=w["see"]))
    assert [y["key"] for y in m["data"]["items"] if y["work"]] == ["place_value", "place", "place_bank", "place_call"]
    assert "179(3)(c)" in str(m["told"]) and "12 of the articles" in str(m["told"]).replace("Article ", "")
    fill(c, w, bid)
    assert post(i, "board/decide", really=True).status_code == 403
    ok(post(i, "board/decide", "okay", really=True))
    fill(c, w, gid, notice_on=ago(35))
    notice = text(c.get(f"/api/roc/meetings/{gid}/papers/m{gid}-notice.pdf", headers=w["see"]).content)
    assert "Proposed allottees" in notice and "Sample Valuers" in notice and "15.00" in notice  # 3,000 of 20,000 after
    ok(post(i, "general/decide", "okay", really=True))
    d = get(i)
    assert d["marks"] == {"board": "passed", "general": "passed"} and d["locked"] and save(i, price="430").status_code == 403
    letter = {"who": w["r"], "on": ago(18), "how": "Email"}
    assert "MGT-14" in rows(i, "sent", [letter]).json()["detail"]
    mark(c, w, i, "general", ago(19))
    assert rows(i, "sent", [{**letter, "on": ago(20)}]).status_code == 400
    ok(rows(i, "sent", [letter]))
    # 30 days from the names
    assert any("More than" in x["text"] or "more than 30" in x["text"] for x in get(i)["checks"]) is False
    assert rows(i, "money", [{"who": w["t"], "on": ago(10), "amount": 840000}]).status_code == 400
    ok(rows(i, "sent", [letter, {**letter, "who": w["t"]}]))
    assert c.put(f"/api/roc/placements/{i}/letter", headers=w["make"], json={"answers": {"risks": "None"}}).status_code == 403
    ok(c.put(f"/api/roc/placements/{i}/letter", headers=w["admin"], json={"answers": {"risks": "None", "other": "x"}, "edit_reason": WHY}))
    assert get(i)["letter"]["answers"] == {"risks": "None"}
    pas4 = paper(c, w, i, f"pas4-{w['r']}")
    assert "FORM PAS-4" in pas4 and "12,60,000" in pas4 and "3,000" in pas4 and "PART B" in pas4
    assert "FORM PAS-5" in paper(c, w, i, "pas5") and "Ravi Sample" in paper(c, w, i, "pas5")
    assert rows(i, "money", [{"who": w["r"], "on": ago(19), "amount": 1}]).status_code == 400
    ok(rows(i, "money", [{"who": w["r"], "on": ago(12), "amount": 1260000, "ref": "N1"}, {"who": w["t"], "on": ago(10), "amount": 840001}]))
    assert post(i, "allot/meeting", on=ago(11)).status_code == 400 and post(i, "allot/meeting", meeting=bid).status_code in (400, 409)
    aid = ok(post(i, "allot/meeting", on=ago(3)))["meeting"]
    fill(c, w, aid)
    assert "whole number" in post(i, "allot/decide", "okay", really=True).json()["detail"]
    ok(rows(i, "money", [{"who": w["r"], "on": ago(12), "amount": 1260000, "ref": "N1"}, {"who": w["t"], "on": ago(10), "amount": 840000}]))
    d = get(i)
    assert [(r["shares"], r["nos"].replace(",", "")) for r in d["rows"]] == [(3000, "15001 to 18000"), (2000, "18001 to 20000")] and d["allot_by"] == ago(-48)
    ok(post(i, "allot/decide", "okay", really=True))
    d = get(i)
    form = d["forms"][1]
    assert d["marks"]["allot"] == "passed" and form["by"] == ago(-12) and ["Number of allottees", "2"] in form["rows"] and ["Paid-up capital after the allotment", "20,000 shares, Rs. 2,00,000"] in form["rows"]
    assert len(d["certificates"]) == 2 and d["certs"]["by"] and any("Form 165" in x[0] and "Ravi" in x[0] and "Tara" not in x[0] for x in d["later"])
    assert {h["who"]: h["after"] for h in d["holders"]}["Ravi Sample"] == 3000
    minutes = text(c.get(f"/api/roc/meetings/{aid}/papers/m{aid}-minutes.pdf", headers=w["see"]).content)
    assert "15001 to 18000" in minutes and "from Ravi Sample" in minutes
    for key, says in (("allottees", "LIST OF ALLOTTEES"), ("letters", "has allotted you"), ("entry", "MGT-1"), ("forms", "PAS-3")):
        assert says in paper(c, w, i, key), key
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/roc/placements/{i}/papers.zip", headers=w["see"]).content))
    assert sum("Extract" in n for n in z.namelist()) >= 2 and "After the allotment/MGT-14 and PAS-3.xlsx" in z.namelist()
    # staff can't change what is passed; a Super Admin can, and the register follows
    assert rows(i, "money", []).status_code == 403
    assert c.put(f"/api/roc/placements/{i}", headers=w["admin"], json={**d["offer"], "price": "420", "objects": "two machines"}).status_code == 400
    ok(save(i, "admin", WHY, objects="two machines"))
    assert get(i)["marks"] == {"board": "passed", "general": "passed", "allot": "passed"} and get(i)["edited"]["why"] == WHY
    # an undo goes from the last one back
    assert post(i, "general/undo", "admin", reason="Wrong").status_code == 409 and post(i, "allot/undo", "okay", reason="Wrong").status_code == 403
    ok(post(i, "allot/undo", "admin", reason="Wrong day"))
    d = get(i)
    assert d["cancelled"] == "Wrong day" and "allot" not in d["marks"] and not d["certificates"]
    ok(post(i, "allot/decide", "okay", really=True))
    # the last steps, and the lock
    mark(c, w, i, "allot", ago(1))
    assert post(i, "allot/undo", "admin", reason="Wrong").status_code == 409
    ok(c.put(f"/api/roc/clients/{w['co']}/done", headers=w["make"], json={"key": get(i)["certs"]["key"], "on": ago(0)}))
    d = get(i)
    assert d["state"] == {"text": "Finished", "by": None, "late": False, "open": False} and all(x["done"] for x in d["steps"])
    assert c.request("DELETE", f"/api/roc/placements/{i}", headers=w["okay"], json={"reason": "Mistake"}).status_code in (403, 409)
    lst = ok(c.get("/api/roc/placements", headers=w["see"]))["placements"]
    assert lst[0]["id"] == i and lst[0]["allotted"] == ago(3) and not lst[0]["form"]
    ok(c.post(f"/api/roc/placements/{i}/files/pas3", headers=w["make"], files={"file": ("p.pdf", PDF, "application/pdf")}))


def test_a_withdrawn_offer_is_paid_back(c, w):  # noqa: F811
    new, get, save, post, rows = tools(c, w)
    i = new()
    ok(save(i, **offer(w, opens=ago(118), closes=ago(110), value_on=ago(150), report_on=ago(149))))
    to_letters(c, w, i, 140, 120)
    ok(rows(i, "money", [{"who": w["r"], "on": ago(100), "amount": 1260000}]))
    d = get(i)
    assert any("More than 60 days" in x["text"] and x["ok"] is False for x in d["checks"])
    j = new()  # a second offer can't go out meanwhile
    ok(save(j, **offer(w)))
    assert any("still open" in x["text"] and x["ok"] is False for x in get(j)["checks"])
    ok(c.request("DELETE", f"/api/roc/placements/{j}", headers=w["make"]))
    assert rows(i, "back", [{"who": w["r"], "on": ago(5)}]).status_code == 409 and post(i, "withdraw", on=ago(6), why="The machine is not needed").status_code == 403
    ok(post(i, "withdraw", "okay", on=ago(6), why="The machine is not needed"))
    d = get(i)
    assert d["refunds"] and d["state"]["text"] == "Money paid back" and d["state"]["late"]
    ok(rows(i, "back", [{"who": w["r"], "on": ago(5), "ref": "N9"}]))
    d = get(i)
    assert float(d["interest"][str(w["r"])]) == 14498.63 and d["state"]["text"] == "Money paid back" and not d["state"]["open"]
    assert "14,498.63" in paper(c, w, i, "back") and {p["key"] for p in d["papers"]} == {f"pas4-{w['r']}", f"pas4-{w['t']}", "pas5", "back"}
    assert rows(i, "back", []).status_code == 403
    assert c.delete(f"/api/roc/placements/{i}/withdraw", headers=w["admin"]).status_code == 409


def test_preference_shares_for_an_asset(c, w):  # noqa: F811
    new, get, save, post, _ = tools(c, w)
    i = new()
    ok(save(i, **offer(w, cls="Preference", to="members", paid_in="asset", given="a packing machine", lines=[{"who": w["m"], "shares": 1000}], price="100", value="100", rate="9", redeem_on=f"{date.today().year + 10}-03-31")))
    d = get(i)
    assert d["pref"] and not d["cash"]
    bid, gid = to_letters(c, w, i)
    m = ok(c.get(f"/api/roc/meetings/{gid}", headers=w["see"]))
    assert "9% cumulative redeemable preference" in str(m["told"]) and "sections 42, 55 and 62(1)(c)" in str(m["told"]) and "rule 14(1)" not in str(m["told"])
    aid = ok(post(i, "allot/meeting", on=ago(4)))["meeting"]
    fill(c, w, aid)
    ok(post(i, "allot/decide", "okay", really=True))
    d = get(i)
    assert ["Number of allottees", "1"] in d["forms"][1]["rows"] and "Other than cash: a packing machine" in paper(c, w, i, "allottees")
    # only a Super Admin deletes what is recorded; the minutes that stay keep the table of the statement
    gone = lambda who, **x: c.request("DELETE", f"/api/roc/placements/{i}", headers=w[who], json=x)  # noqa: E731
    assert gone("okay", reason="Mistake").status_code in (403, 409)
    ok(gone("admin", reason="Mistake"))
    assert c.get(f"/api/roc/placements/{i}", headers=w["see"]).status_code == 404 and not any(x["cls"] == "Preference" for x in holds(c, w)["certificates"] if not x.get("ended"))




def test_what_is_not_passed_and_a_change_of_the_day(c, w):  # noqa: F811
    new, get, save, post, _ = tools(c, w)
    i = new()
    ok(save(i, **offer(w, lines=[{"who": w["r"], "shares": 10}])))
    bid = ok(post(i, "board/meeting", on=ago(40)))["meeting"]
    gid = ok(post(i, "general/meeting", on=ago(20)))["meeting"]
    fill(c, w, bid)
    ok(post(i, "board/decide", "okay", really=True))
    words = str(ok(c.get(f"/api/roc/meetings/{gid}", headers=w["see"]))["told"])
    assert "[none, or which]" in words and "No Director, key manager" not in words  # not said before someone answers it
    ok(c.put(f"/api/roc/placements/{i}/letter", headers=w["make"], json={"answers": {"interest": "None"}}))
    assert "No Director, key manager" in str(ok(c.get(f"/api/roc/meetings/{gid}", headers=w["see"]))["told"])
    fill(c, w, gid, notice_on=ago(35))
    ok(post(i, "general/decide", "okay", really=True))
    # a Super Admin moves the day of the members' meeting, and the last date of the form follows
    m = ok(c.get(f"/api/roc/meetings/{gid}", headers=w["see"]))
    late = c.put(f"/api/roc/meetings/{gid}", headers=w["admin"], json={"on": ago(41), "data": m["data"], "why": WHY})
    assert late.status_code == 400 and "Check the date" in late.json()["detail"]
    ok(c.put(f"/api/roc/meetings/{gid}", headers=w["admin"], json={"on": ago(18), "data": m["data"], "why": WHY}))
    d = get(i)
    assert d["general"]["on"] == ago(18) and d["forms"][0]["by"] == ago(-12) and d["marks"] == {"board": "passed", "general": "passed"}
    ok(post(i, "general/undo", "admin", reason="It was not passed"))
    ok(post(i, "general/decide", "okay", really=True, passed=False))
    d = get(i)
    assert d["state"] == {"text": "Not approved", "by": None, "late": False, "open": False} and d["papers"] == [] and not d["forms"][0]["key"]
