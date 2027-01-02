"""ROC > Resolutions: the standard ones, the first Board meeting, circulation, the members, a class of shares and the creditors. Made-up names."""

import io
import zipfile
from datetime import date, timedelta

import pytest
from openpyxl import Workbook

from app.roc import standard as sd
from app.roc import yearly as yr
from tests.test_roc import START, c, login, person, put, text  # noqa: F401
from tests.test_roc_work import PDF, ago, fill


@pytest.fixture(scope="module")
def w(c):  # noqa: F811
    h = login(c, "admin@sreshta.local")
    made = {"admin": h}
    for who in ("old", "new"):
        made[who] = c.post("/api/admin/clients", headers=h, json={"name": f"{who.title()} Resolve Private Limited"}).json()["id"]
    for who, can in (("see", ["bills:view"]), ("make", ["bills:view", "bills:prepare"]), ("okay", ["bills:view", "bills:prepare", "bills:approve"])):
        uid = c.post("/api/admin/users", headers=h, json={"name": who, "email": f"{who}@resolve.test", "password": "Something-1234"}).json()["id"]
        for cid in (made["old"], made["new"]):
            assert c.put(f"/api/admin/users/{uid}/grants", headers=h, json={"client_id": cid, "permissions": can}).status_code == 200
        made[who] = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": f"{who}@resolve.test", "password": "Something-1234"}).json()["token"]}
    for which, begun in (("old", "2020-05-01"), ("new", ago(20))):
        cid = made[which]
        assert c.put(f"/api/roc/clients/{cid}", headers=h, json={**START, "incorporated": begun, "cin": "U74999KA2020PTC000000" if which == "old" else "U74999KA2026PTC000001"}).status_code == 200
        mine = {n[0].lower(): person(c, h, cid, f"{n} Sample", din=d, father="Parent Sample", address="2 Sample Street", nationality="Indian") for n, d in (("Asha", "00000001"), ("Bala", "00000002"), ("Chitra", "00000003"))}
        put(c, made, cid, "capital", begun, rows=[{"cls": "Equity", "face": 10, "shares": 20000}, {"cls": "Preference", "face": 100, "shares": 5000}])
        put(c, made, cid, "allot", begun, how="subscribed", cls="Equity", lines=[{"to": mine[i], "shares": 4000} for i in "ab"])
        if which == "old":
            put(c, made, cid, "allot", "2021-05-01", how="private", cls="Preference", lines=[{"to": mine["a"], "shares": 800}, {"to": mine["c"], "shares": 200}])
        for i in "abc":
            put(c, made, cid, "director_in", begun, who=mine[i], post="Director")
        made[f"p_{which}"] = mine
    return made


def tools(c, w, which="old"):  # noqa: F811
    ok = lambda r: (r.status_code == 200 or pytest.fail(r.text)) and r.json()  # noqa: E731
    new = lambda who, key="own": ok(c.post(f"/api/roc/clients/{w[which]}/resolutions", headers=w["make"], json={"who": who, "key": key}))["id"]  # noqa: E731
    get = lambda i: ok(c.get(f"/api/roc/resolutions/{i}", headers=w["see"]))  # noqa: E731
    save = lambda i, values=None, **x: (lambda r: c.put(f"/api/roc/resolutions/{i}", headers=w["make"], json={**r, **x, "values": {**r["values"], **(values or {})}}))(get(i)["res"])  # noqa: E731
    post = lambda i, what, who="make", **x: c.post(f"/api/roc/resolutions/{i}/{what}", headers=w[who], json=x)  # noqa: E731
    return ok, new, get, save, post


def paper(c, w, i, key):  # noqa: F811
    r = c.get(f"/api/roc/resolutions/{i}/papers/{key}.pdf", headers=w["see"])
    assert r.status_code == 200, r.text
    return text(r.content)


def record(c, w, which="old"):  # noqa: F811
    return c.get(f"/api/roc/clients/{w[which]}", headers=w["see"]).json()


def test_the_standard_words(c, w):  # noqa: F811
    for s in [*sd.ALL.values(), *sd.OWN.values()]:
        assert sd.names_in(s.text + s.note + s.minutes) <= sd.known(s), s.key
    d = c.get("/api/roc/standard", headers=w["see"]).json()
    assert len(d["rows"]) == len(sd.ALL) - 1 and not d["can_change"] and {x["who"] for x in d["rows"]} == set(sd.WHO)
    was = next(x for x in d["rows"] if x["key"] == "gst")
    body = {"title": was["title"], "text": was["text"] + "\nRESOLVED FURTHER THAT the seal of {company} may be used.", "note": "", "minutes": ""}
    assert c.put("/api/roc/standard/gst", headers=w["okay"], json=body).status_code == 403
    assert "{wrong}" in c.put("/api/roc/standard/gst", headers=w["admin"], json={**body, "text": body["text"] + " {wrong}"}).json()["detail"]
    ok, new, get, save, post = tools(c, w)
    i = new("board", "gst")
    assert c.put("/api/roc/standard/gst", headers=w["admin"], json=body).status_code == 200
    assert "the seal of Old Resolve Private Limited" in get(i)["text"]
    assert c.delete("/api/roc/standard/gst", headers=w["admin"]).status_code == 200 and "seal" not in get(i)["text"]
    # all of them can be opened, and every paper that is there can be made
    for s in sd.ALL.values():
        j = new(s.who, s.key)
        for p in get(j)["papers"]:
            assert p["later"] or paper(c, w, j, p["key"])
        ok(c.request("DELETE", f"/api/roc/resolutions/{j}", headers=w["make"]))
    assert c.post(f"/api/roc/clients/{w['old']}/resolutions", headers=w["see"], json={"who": "board"}).status_code == 403
    assert c.post(f"/api/roc/clients/{w['old']}/resolutions", headers=w["make"], json={"who": "members", "key": "gst"}).status_code == 404


def test_the_first_board_meeting(c, w):  # noqa: F811
    ok, new, get, save, post = tools(c, w, "new")
    url, a, b = f"/api/roc/clients/{w['new']}/resolutions/first", w["p_new"]["a"], w["p_new"]["b"]
    mid = ok(c.post(url, headers=w["make"], json={"on": ago(5)}))["meeting"]
    assert c.post(url, headers=w["make"], json={"on": ago(4)}).status_code == 409
    see = lambda: ok(c.get(f"/api/roc/resolution-meetings/{mid}", headers=w["see"]))  # noqa: E731
    d = see()
    assert len(d["rows"]) == 12 and d["first"] and d["dates"][0]["by"] == str(date.today() + timedelta(days=10)) and "Asha Sample (DIN 00000001)" in d["rows"][1]["text"] and not d["more"]
    by = {get(r["id"])["res"]["key"]: r["id"] for r in d["rows"]}
    ok(save(by["auditors_first"], {"firm": "Sample Audit & Co", "frn": "000000S"}))
    assert post(by["bank_first"], "circulation").status_code in (404, 405)
    r = save(by["bank_first"], {"bank": "Sample Bank, Jayanagar Branch, Bengaluru", "limit": "x"})
    assert r.status_code == 400 and "number" in r.json()["detail"]
    ok(save(by["bank_first"], {"bank": "Sample Bank, Jayanagar Branch, Bengaluru", "limit": "200000"}))
    assert "are severally" not in get(by["bank_first"])["text"] and "authorised severally to sign" in get(by["bank_first"])["text"] and "each up to Rs. 2,00,000 for one payment, and jointly above that" in get(by["bank_first"])["text"]
    ok(save(by["certificates"], {"sign": [a, b]}))
    fill(c, {**w, "co": w["new"], "a": a}, mid, place="1 Sample Road, Bengaluru")
    all_ = f"/api/roc/resolution-meetings/{mid}/decide"
    assert c.post(all_, headers=w["make"], json={"really": True}).status_code == 403
    r = c.post(all_, headers=w["okay"], json={"really": True})
    assert r.status_code == 400 and "Expenses before incorporation" in r.json()["detail"]
    ok(c.request("DELETE", f"/api/roc/resolutions/{by['expenses']}", headers=w["make"]))
    assert see()["more"] == [{"key": "expenses", "title": "Expenses before incorporation"}]
    assert ok(c.post(all_, headers=w["okay"], json={"really": True}))["done"] == 11
    d = see()
    assert d["meeting"]["held"] and all(r["mark"] == "passed" for r in d["rows"])
    now = record(c, w, "new")
    assert any("Sample Audit & Co" in str(x) for x in now["events"]) and any(x["key"].startswith("adt1:") for x in now["dues"])
    x = get(by["bank_first"])
    assert x["marks"] == {"board": "passed"} and next(p for p in x["papers"] if p["key"] == "copy")["name"] == "Extract for the bank, with specimen signatures"
    got = paper(c, w, by["bank_first"], "copy")
    assert "Specimen signature" in got and "CERTIFIED TRUE COPY" in got and "Sample Bank" in got
    lines = [r for r in c.get("/api/roc/resolutions", headers=w["see"]).json()["resolutions"] if r["client"] == w["new"]]
    assert len(lines) == 1 and lines[0]["count"] == 11 and lines[0]["to"].endswith(f"/meeting/{mid}")
    # what comes after it: the copy for the bank
    t = next(s for s in x["steps"] if s["tick"])
    ok(c.put(f"/api/roc/resolutions/{by['bank_first']}/ticks/{t['tick']}", headers=w["make"], json={"done": True}))
    assert next(s for s in get(by["bank_first"])["steps"] if s["tick"])["done"]
    # recorded, so a person who only prepares can't delete it
    i = by["auditors_first"]
    assert [x["title"] for x in get(i)["forms"]] == ["ADT-1"]
    assert c.request("DELETE", f"/api/roc/resolutions/{i}", headers=w["make"], json={"reason": "Wrong"}).status_code == 403


def test_by_circulation(c, w):  # noqa: F811
    ok, new, get, save, post = tools(c, w)
    a, b, ch = (w["p_old"][i] for i in "abc")
    i = new("board", "pf_esi")
    ok(save(i, how="circulation", why="The first wages are due."))
    send = lambda **x: c.put(f"/api/roc/resolutions/{i}/circulation", headers=w["make"], json={**get(i)["circ"], **x})  # noqa: E731
    assert send(sent_on=str(date.today() + timedelta(days=1))).status_code == 400
    ok(send(sent_on=ago(6)))
    assert get(i)["circ"]["reply_by"] == str(date.today() + timedelta(days=1)) and get(i)["circ"]["no"].startswith("01/") and save(i, why="x").status_code == 409
    ok(send(replies=[{"who": a, "vote": "yes", "on": ago(4)}]))
    assert post(i, "own/decide", "okay", really=True).status_code == 400 and post(i, "board/meeting", on=ago(1)).status_code == 409
    ok(send(replies=[{"who": a, "vote": "yes", "on": ago(4)}, {"who": ch, "vote": "meeting", "on": ago(4)}, {"who": b, "vote": "yes", "on": ago(3)}]))
    assert "One third" in get(i)["tally"]["text"]
    ok(send(replies=[{"who": a, "vote": "yes", "on": ago(4)}, {"who": ch, "vote": "no", "on": ago(4)}, {"who": b, "vote": "yes", "on": ago(3)}]))
    assert post(i, "own/decide", really=True).status_code == 403
    ok(post(i, "own/decide", "okay", really=True))
    d = get(i)
    assert d["marks"] == {"own": "passed"} and d["begins"] == ago(3) and not d["forms"]
    assert "passed on " + yr.day(date.fromisoformat(ago(3))) in paper(c, w, i, "replies") and "under section 175" in " ".join(paper(c, w, i, "copy").split())
    mid = ok(post(i, "board/meeting", on=ago(1)))["meeting"]
    fill(c, {**w, "co": w["old"], "a": a}, mid)
    told = str(c.get(f"/api/roc/meetings/{mid}", headers=w["see"]).json()["told"])
    assert "Resolution by circulation No. 01/" in told and "2 for and 1 against" in told
    ok(c.post(f"/api/roc/meetings/{mid}/held", headers=w["okay"], json={"really": True}))
    assert post(i, "undo", "admin", reason="Wrong").status_code == 409
    # kept and finished, so only a Super Admin deletes it; the minutes keep their words
    ok(c.post(f"/api/roc/resolutions/{i}/files/minutes", headers=w["make"], files={"file": ("signed.pdf", PDF, "application/pdf")}))
    assert get(i)["state"]["text"] == "Finished"
    assert c.request("DELETE", f"/api/roc/resolutions/{i}", headers=w["okay"], json={"reason": "Wrong"}).status_code == 403
    ok(c.request("DELETE", f"/api/roc/resolutions/{i}", headers=w["admin"], json={"reason": "Made twice"}))
    assert "Resolution by circulation No. 01/" in str(c.get(f"/api/roc/meetings/{mid}", headers=w["see"]).json()["told"])
    # a matter for a meeting can't go round
    i = new("board", "loan_bank")
    assert save(i, how="circulation").status_code == 400


def test_the_members(c, w):  # noqa: F811
    ok, new, get, save, post = tools(c, w)
    a = w["p_old"]["a"]
    i, j = new("members", "capital"), new("members", "articles")
    ok(save(i, {"shares": "15000"}, why="More shares are to be issued."))
    assert "above the present one" in str(get(i)["checks"])
    ok(save(i, {"shares": "50000"}))
    assert "is increased from Rs. 7,00,000, divided into 20,000 Equity shares of Rs. 10 each and 5,000 Preference shares of Rs. 100 each to Rs. 10,00,000" in get(i)["text"]
    ok(save(j, why="New articles."))
    egm = ok(post(i, "general/meeting", on=ago(10)))["meeting"]
    board = ok(post(i, "board/meeting", on=ago(35)))["meeting"]
    ok(post(j, "general/meeting", meeting=egm))
    d = get(j)
    assert d["board"]["id"] == board and post(j, "board/meeting", on=ago(34)).status_code == 409
    told = str(c.get(f"/api/roc/meetings/{board}", headers=w["see"]).json()["told"])
    assert "Increase the authorised capital and Change the articles" in told
    # the one that calls the meeting goes, and the other takes over
    k = new("members", "loans_above")
    ok(save(k, {"amount": "9000000"}, why="Needed."))
    ok(post(k, "general/meeting", meeting=egm))
    ok(c.request("DELETE", f"/api/roc/resolutions/{k}", headers=w["make"]))
    for m, when in ((board, 43), (egm, 35)):
        fill(c, {**w, "co": w["old"], "a": a}, m, notice_on=ago(when))
    ok(post(j, "general/decide", "okay", really=True))
    ok(post(i, "general/decide", "okay", really=True))
    d = get(i)
    assert d["marks"] == {"general": "passed", "entry": "passed"} and [x["title"] for x in d["forms"]] == ["SH-7"] and "from Rs. 7,00,000" in d["text"] and d["steps"][0]["done"]
    assert next(x for x in record(c, w)["classes"] if x["cls"] == "Equity")["shares"] == 50000
    d = get(j)
    assert [x["title"] for x in d["forms"]] == ["MGT-14"] and d["forms"][0]["by"] == str(date.today() + timedelta(days=20)) and ["Section", "14, change of the articles of association"] in d["forms"][0]["rows"]
    assert "Special resolution" in paper(c, w, j, "mgt14") and c.get(f"/api/roc/resolutions/{j}/mgt14.xlsx", headers=w["see"]).status_code == 200
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/roc/resolutions/{j}/papers.zip", headers=w["see"]).content))
    assert "After it is passed/MGT-14.xlsx" in z.namelist() and any("Explanatory" in n or "otice" in n for n in z.namelist())
    # the form is filed, which locks it
    ok(c.put(f"/api/roc/clients/{w['old']}/done", headers=w["make"], json={"key": d["forms"][0]["key"], "on": ago(0), "srn": "AB1234567"}))
    assert get(j)["delete"] == {"done": True, "may": False, "reason": True} and post(j, "undo", "okay", reason="Wrong").status_code == 403
    # recorded by mistake
    assert c.request("DELETE", f"/api/roc/resolutions/{i}", headers=w["make"], json={"reason": "Wrong"}).status_code == 403
    ok(post(i, "undo", "admin", reason="Wrong number"))
    assert next(x for x in record(c, w)["classes"] if x["cls"] == "Equity")["shares"] == 20000 and get(i)["cancelled"] == "Wrong number" and not get(i)["forms"]
    ok(c.request("DELETE", f"/api/roc/resolutions/{i}", headers=w["okay"], json={"reason": "Not needed"}))
    assert "Increase the authorised capital" in str(c.get(f"/api/roc/meetings/{egm}", headers=w["see"]).json()["told"])


def test_a_class_and_the_creditors(c, w):  # noqa: F811
    ok, new, get, save, post = tools(c, w)
    i = new("preference", "class_rights")
    d = get(i)
    assert d["res"]["cls"] == "Preference" and [(y["name"], y["value"]) for y in d["own"]["holders"]] == [("Asha Sample", "800"), ("Chitra Sample", "200")]
    ok(save(i, {"change": "the rate of the fixed dividend goes from 9% to 8% a year", "from": ago(1)}, why="To save cash."))
    own = lambda i, **x: c.put(f"/api/roc/resolutions/{i}/own", headers=w["make"], json={**get(i)["own"], **x})  # noqa: E731
    h = d["own"]["holders"]
    ok(own(i, on=ago(2), notice_on=ago(30), start="11:00", end="11:30", chair="Asha Sample", first="Asha Sample", second="Chitra Sample", holders=[{**h[0], "came": "person", "vote": "no"}, {**h[1], "came": "person", "vote": "yes"}]))
    assert post(i, "own/decide", "okay", really=True).status_code == 400
    ok(own(i, holders=[{**h[0], "came": "person", "vote": "yes"}, {**h[1], "came": "person", "vote": "yes"}]))
    assert "27 clear days" in str(get(i)["checks"])
    ok(post(i, "own/decide", "okay", really=True))
    d = get(i)
    assert [x["title"] for x in d["forms"]] == ["MGT-14"] and "SEPARATE MEETING" in paper(c, w, i, "minutes") and "100.00%" in paper(c, w, i, "minutes")
    assert own(i, chair="x").status_code == 403
    # the creditors, from an Excel sheet and in writing
    i = new("creditors", "time")
    ok(save(i, {"as_on": ago(20), "number": "6", "from": ago(-20)}, how="consent", why="To pay all in full."))
    wb, out = Workbook(), io.BytesIO()
    for row in (["Name", "Amount (Rs.)"], ["First Supplier", 300000], ["Second Supplier", "2,00,000"], ["Total", 500000]):
        wb.active.append(row)
    wb.save(out)
    got = ok(c.post(f"/api/roc/resolutions/{i}/holders", headers=w["make"], files={"file": ("list.xlsx", out.getvalue())}))["holders"]
    assert [(y["name"], y["value"]) for y in got] == [("First Supplier", "300000"), ("Second Supplier", "200000")]
    assert c.post(f"/api/roc/resolutions/{i}/holders", headers=w["make"], files={"file": ("list.xlsx", b"x")}).status_code == 400
    ok(own(i, holders=[{**got[0], "vote": "yes", "on": ago(3)}, got[1]]))
    assert "Rs. 5,00,000" in get(i)["text"] and get(i)["tally"]["ok"]
    assert "First Supplier" in paper(c, w, i, "consents")
    ok(post(i, "own/decide", "okay", really=True))
    assert get(i)["begins"] == ago(3) and not get(i)["forms"]


def test_own_words_and_a_later_office(c, w):  # noqa: F811
    ok, new, get, save, post = tools(c, w)
    i = new("board")
    assert "the title" in str(get(i)["checks"])
    ok(save(i, title="New software", text="RESOLVED THAT the Company buys new software."))
    ok(post(i, "board/meeting", on=ago(2)))
    j = new("board", "office_same")
    ok(save(j, {"address": "9 New Road, Bengaluru", "from": ago(-3)}))
    ok(post(j, "board/meeting", meeting=get(i)["board"]["id"]))
    fill(c, {**w, "co": w["old"], "a": w["p_old"]["a"]}, get(i)["board"]["id"])
    ok(post(i, "board/decide", "okay", really=True, passed=False))
    ok(post(j, "board/decide", "okay", really=True))
    assert get(i)["state"]["text"] == "Not passed" and get(j)["marks"] == {"board": "passed"} and post(j, "enter", "okay").status_code == 400
    rows = c.get("/api/roc/resolutions", headers=w["see"]).json()
    assert {x["text"] for x in rows["resolutions"] if x["id"] == i} == {"Not passed"} and rows["tiles"]["year"]


def test_a_members_meeting_after_incorporation(c, w):  # noqa: F811
    ok, new, get, save, post = tools(c, w, "new")
    i = new("members", "objects")
    r = ok(c.post(f"/api/roc/resolutions/{i}/preview", headers=w["see"], json={**get(i)["res"], "values": {"objects": "to sell spices"}}))
    assert "by adding the following: to sell spices" in r["text"] and "new objects" in str(get(i)["checks"])
    board = ok(post(i, "board/meeting", on=ago(1)))["meeting"]
    mid = ok(c.post(f"/api/roc/clients/{w['new']}/resolutions/together", headers=w["make"], json={"on": ago(-25), "keys": ["capital", "articles"], "board": board}))["meeting"]
    d = ok(c.get(f"/api/roc/resolution-meetings/{mid}", headers=w["see"]))
    assert d["type"] == "EGM" and [r["title"] for r in d["rows"]] == ["Increase the authorised capital", "Change the articles"] and not d["first"]
    assert "Increase the authorised capital and Change the articles" in str(c.get(f"/api/roc/meetings/{board}", headers=w["see"]).json()["told"])
    assert get(d["rows"][1]["id"])["board"]["id"] == board
