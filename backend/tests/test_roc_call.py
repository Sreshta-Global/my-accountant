"""ROC > Compliances > Forfeiture of shares: a call, its money, the notice, the forfeiture, the re-issue, and who may change what. Made-up names."""

import io
import zipfile
from datetime import date

import pytest

from tests.test_roc import START, c, login, person, put, text  # noqa: F401
from tests.test_roc_work import PDF, ago, fill

WHY = "Wrong in the minutes"


def firm(c, h, name):  # noqa: F811
    """A company with two partly paid groups of 5 rupees: Kiran 1,000 and Meena 2,000."""
    cid = c.post("/api/admin/clients", headers=h, json={"name": name}).json()["id"]
    made = {"admin": h, "co": cid}
    tag = name.split()[0].lower()
    for who, can in (("see", ["bills:view"]), ("make", ["bills:view", "bills:prepare"]), ("okay", ["bills:view", "bills:prepare", "bills:approve"])):
        uid = c.post("/api/admin/users", headers=h, json={"name": who, "email": f"{who}@{tag}.test", "password": "Something-1234"}).json()["id"]
        assert c.put(f"/api/admin/users/{uid}/grants", headers=h, json={"client_id": cid, "permissions": can}).status_code == 200
        made[who] = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": f"{who}@{tag}.test", "password": "Something-1234"}).json()["token"]}
    assert c.put(f"/api/roc/clients/{cid}", headers=h, json=START).status_code == 200
    made |= {n[0].lower(): person(c, h, cid, f"{n} Sample", din=d, father="Parent Sample", address="2 Sample Street", nationality="Indian", email=f"{n.lower()}@example.com") for n, d in (("Asha", "00000011"), ("Kiran", "00000012"), ("Meena", ""), ("Ravi", ""))}
    put(c, made, cid, "capital", "2020-05-01", rows=[{"cls": "Equity", "face": 10, "shares": 50000}])
    put(c, made, cid, "allot", "2020-05-01", how="subscribed", cls="Equity", lines=[{"to": made[i], "shares": 5000} for i in "ak"])
    put(c, made, cid, "allot", "2021-05-01", how="private", cls="Equity", price="10", lines=[{"to": made["k"], "shares": 1000, "paid": "7.50"}, {"to": made["m"], "shares": 2000, "paid": "7.50"}])
    for i in "ak":
        put(c, made, cid, "director_in", "2020-05-01", who=made[i], post="Director")
    return made


@pytest.fixture(scope="module")
def h(c):  # noqa: F811
    return login(c, "admin@sreshta.local")


def ok(r):
    return (r.status_code == 200 or pytest.fail(r.text)) and r.json()


class Tools:
    def __init__(self, c, w):  # noqa: F811
        self.c, self.w = c, w
        self.i = ok(c.post(f"/api/roc/clients/{w['co']}/calls", headers=w["make"]))["id"]
        self.at = f"/api/roc/calls/{self.i}"

    def get(self):
        return ok(self.c.get(self.at, headers=self.w["see"]))

    def save(self, role="make", edit_reason=None, **x):
        return self.c.put(self.at, headers=self.w[role], json={**self.get()["call"], **x, "edit_reason": edit_reason})

    def put(self, what, by="make", **x):
        return self.c.put(f"{self.at}/{what}", headers=self.w[by], json=x)

    def post(self, what, by="make", **x):
        return self.c.post(f"{self.at}/{what}", headers=self.w[by], json=x)

    def pass_(self, part, on, passed=True):
        mid = ok(self.post(f"{part}/meeting", on=on))["meeting"]
        fill(self.c, self.w, mid)
        ok(self.post(f"{part}/decide", "okay", really=True, passed=passed))
        return mid

    def paper(self, key):
        r = self.c.get(f"{self.at}/papers/{key}.pdf", headers=self.w["see"])
        assert r.status_code == 200, r.text
        return " ".join(text(r.content).split())

    def record(self):
        return ok(self.c.get(f"/api/roc/clients/{self.w['co']}", headers=self.w["see"]))

    def forfeited(self):
        """Up to the forfeiture of Meena's 2,000 shares."""
        w = self.w
        ok(self.save(each="2.50", pay_by=ago(60), read=True, by=w["a"], purpose="a packing machine", bank="Sample Bank, account 123"))
        b = self.pass_("board", ago(90))
        ok(self.put("letters", rows=[{"who": w[i], "on": ago(88), "got": ago(85)} for i in "km"]))
        ok(self.put("money", rows=[{"who": w["k"], "on": ago(70), "amount": 2500}]))
        ok(self.post("paid", "okay", really=True))
        ok(self.put("last", last=ago(25)))
        n = self.pass_("warn", ago(50))
        ok(self.put("notices", rows=[{"who": w["m"], "on": ago(49), "got": ago(45), "ref": "EA1"}]))
        return b, n, self.pass_("take", ago(20))


def shares(r):
    return str(r)


def test_from_the_call_to_the_reissue(c, h):  # noqa: F811
    w = firm(c, h, "Callone Foods Private Limited")
    assert c.post(f"/api/roc/clients/{w['co']}/calls", headers=w["see"]).status_code == 403
    t = Tools(c, w)
    d = t.get()
    assert d["call"]["cls"] == "Equity" and float(d["call"]["now"]) == 7.5 and d["number"] == 3000 and d["state"]["open"]
    assert "Read the articles first" in str(d["checks"]) and not d["papers"]
    assert t.save(each="3").status_code == 400  # over the face value
    ok(t.save(each="2.50", pay_by=ago(80), by=w["a"]))
    assert "14 days" in t.post("board/meeting", on=ago(90)).json()["detail"]
    ok(t.save(pay_by=ago(60)))
    assert t.put("letters", rows=[{"who": w["m"], "on": ago(88)}]).status_code == 409 and t.post("warn/meeting", on=ago(50)).status_code == 409
    b = ok(t.post("board/meeting", on=ago(90)))["meeting"]
    fill(c, w, b)
    assert "articles were read" in t.post("board/decide", "okay", really=True).json()["detail"]
    ok(t.save(read=True, purpose="a packing machine", bank="Sample Bank, account 123"))
    m = ok(c.get(f"/api/roc/meetings/{b}", headers=w["see"]))
    assert "179(3)(a)" in str(m["told"]) and "article 13" in str(m["told"]) and "7,500" in str(m["told"])
    assert m["data"]["items"][-1]["interested"] == [w["k"]]
    assert t.post("board/decide", really=True).status_code == 403
    ok(t.post("board/decide", "okay", really=True))
    assert t.save(each="2").status_code == 403  # passed: a Super Admin only
    assert t.put("letters", rows=[{"who": w["m"], "on": ago(91)}]).status_code == 400 and t.put("letters", rows=[{"who": w["a"], "on": ago(88)}]).status_code == 400
    ok(t.put("letters", rows=[{"who": w[i], "on": ago(88), "got": ago(85)} for i in "km"]))
    said = t.paper(f"letter-{w['m']}")
    assert "5,000" in said and "First call" in said and "10% a year" in said
    assert t.put("money", rows=[{"who": w["k"], "on": ago(70), "amount": 2600}]).status_code == 400
    ok(t.put("money", rows=[{"who": w["k"], "on": ago(70), "amount": 2500}]))
    assert t.get()["enter"] == [w["k"]] and t.post("paid", really=True).status_code == 403
    ok(t.post("paid", "okay", really=True))
    r = t.record()
    assert "First call paid" in str(r)
    assert t.put("money", rows=[]).status_code == 403
    # the notice
    assert t.post("warn/meeting", on=ago(61)).status_code == 400
    ok(t.put("last", last=ago(40)))
    assert "at least 14 more days" in t.post("warn/meeting", on=ago(50)).json()["detail"]
    ok(t.put("last", last=ago(25)))
    n = t.pass_("warn", ago(50))
    minutes = str(ok(c.get(f"/api/roc/meetings/{n}", headers=w["see"]))["told"])
    assert "2,500" in minutes and "articles 28 and 29" in minutes and "liable to be forfeited" in minutes
    notice = t.paper(f"notice-{w['m']}")
    assert "5,047.95" in notice and "47.95" in notice and "liable to be forfeited" in notice and "article" in notice
    assert "was sent" in t.post("take/meeting", on=ago(20)).json()["detail"]
    ok(t.put("notices", rows=[{"who": w["m"], "on": ago(49)}]))
    assert "reached" in t.post("take/meeting", on=ago(20)).json()["detail"]
    ok(t.put("notices", rows=[{"who": w["m"], "on": ago(49), "got": ago(36)}]))
    assert "A new notice is needed" in t.post("take/meeting", on=ago(20)).json()["detail"]
    ok(t.put("notices", rows=[{"who": w["m"], "on": ago(49), "got": ago(45)}]))
    assert "only after that day" in t.post("take/meeting", on=ago(25)).json()["detail"]
    k = ok(t.post("take/meeting", on=ago(20)))["meeting"]
    d = t.get()
    assert d["lost"][0]["shares"] == 2000 and [x["gone"] for x in d["holders"]].count(True) == 1 and next(x for x in d["holders"] if x["gone"])["after"] == 0
    assert "Re-issue" not in str(d["papers"])
    fill(c, w, k)
    ok(t.post("take/decide", "okay", really=True))
    d = t.get()
    assert d["lost"][0]["certs"] and d["marks"]["take"] == "passed" and d["lost"][0]["shares"] == 2000
    assert d["state"]["open"] and "What is done" in d["state"]["text"]
    assert "47.95" not in t.paper("former") and "article 32" not in t.paper("former") and "cancelled" in t.paper("former")
    told = t.paper("declaration")
    assert "duly forfeited" in told and "article 33" in told
    assert "15,000" in t.paper("books") and "20,000" in t.paper("books")  # 7.50 received and 10 called up on 2,000
    reg = t.paper("entry")
    assert "Forfeit" in reg and "Ceased to be a member" in reg
    r = t.record()
    assert "2,000" in str(r) or "2000" in str(r)
    # kept by the company, then given to another person
    assert t.put("fates", rows=[{"who": w["k"], "what": "keep"}]).status_code == 400
    ok(t.put("fates", rows=[{"who": w["m"], "what": "keep"}]))
    assert t.get()["state"]["text"] == "Kept by the company"
    assert "lowest price is Rs. 2.50" in t.put("fates", rows=[{"who": w["m"], "what": "reissue", "to": w["r"], "price": 2, "paid": 10}]).json()["detail"]
    ok(t.put("fates", rows=[{"who": w["m"], "what": "reissue", "to": w["r"], "price": 8, "paid": 10, "on": ago(12)}]))
    assert t.post("after/meeting", on=ago(21)).status_code == 400
    a = ok(t.post("after/meeting", on=ago(10)))["meeting"]
    fill(c, w, a)
    cert = t.get()["went"][0]["cert"]
    assert cert and f"share certificate no. {cert}" in str(ok(c.get(f"/api/roc/meetings/{a}", headers=w["see"]))["told"])
    ok(t.post("after/decide", "okay", really=True))
    d = t.get()
    assert d["went"][0]["cert"] == cert and d["certs"][0]["no"] == cert and not d["certs"][0]["done"] and d["certificates"][0]["who"] == "Ravi Sample"
    assert d["state"]["text"] == "New share certificate given"
    assert "16,000" in t.paper("transfer") and "Ravi Sample" in t.paper("holder")
    books = t.paper("books")
    assert "Capital reserve" in books and "11,000" in books and "4,000" in books  # 15,000 less the discount of 2 on 2,000
    assert not any(x["left"] for x in d["papers"] if x["key"] in ("transfer", "holder", "declaration", "former"))
    r = c.get(f"{t.at}/papers.zip", headers=w["see"])
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert any("Declaration" in x for x in names) and any("Extract" in x for x in names) and len(names) > 20
    ok(c.put(f"/api/roc/clients/{w['co']}/done", headers=w["make"], json={"key": d["certs"][0]["key"], "on": ago(8)}))
    d = t.get()
    assert not d["state"]["open"] and d["state"]["text"] == "Finished"
    row = next(x for x in ok(c.get("/api/roc/calls", headers=w["see"]))["calls"] if x["id"] == t.i)
    assert row["name"].startswith("Callone") and not row["open"] and not row["free"]
    for who in ("make", "okay"):
        assert c.request("DELETE", t.at, headers=w[who], json={"reason": WHY}).status_code == 403


def test_all_paid_and_part_paid(c, h):  # noqa: F811
    w = firm(c, h, "Calltwo Foods Private Limited")
    t = Tools(c, w)
    ok(t.save(each="2.50", pay_by=ago(60), read=True, by=w["a"]))
    t.pass_("board", ago(90))
    ok(t.put("money", rows=[{"who": w["k"], "on": ago(70), "amount": 2500}, {"who": w["m"], "on": ago(65), "amount": 2000}]))
    ok(t.post("paid", "okay", really=True))
    ok(t.put("last", last=ago(25)))
    t.pass_("warn", ago(50))
    assert "3,000" in t.paper(f"notice-{w['m']}") and "left of" in t.paper(f"notice-{w['m']}")
    ok(t.put("money", rows=[*t.get()["money"], {"who": w["m"], "on": ago(40), "amount": 3000, "interest": "16.44"}]))
    ok(t.put("letters", "admin", rows=[{"who": w[i], "on": ago(88), "got": ago(85)} for i in "km"], edit_reason=WHY))
    assert t.post("take/meeting", on=ago(20)).status_code == 400
    ok(t.post("paid", "okay", really=True))
    d = t.get()
    assert d["state"] == {"text": "All paid", "by": None, "late": False, "open": False} and not d["owing"] and all(x["entered"] for x in d["lines"])
    assert "All equity shares are fully paid" in str(Tools(c, w).get()["checks"])
    # an entry of a payment is taken back by a Super Admin
    assert t.post("paid/undo", "okay", reason=WHY).status_code == 403
    ok(t.post("paid/undo", "admin", reason=WHY))
    assert set(t.get()["enter"]) == {w["k"], w["m"]}


def test_more_time_then_cancelled(c, h):  # noqa: F811
    w = firm(c, h, "Callthree Foods Private Limited")
    t = Tools(c, w)
    ok(t.save(why="made", made_on=ago(100), name="final call", each="2.50", pay_by=ago(60), only=[w["m"]], read=True, by=w["a"], rate=0))
    d = t.get()
    assert d["number"] == 2000 and d["main"] == "warn" and t.post("board/meeting", on=ago(90)).status_code == 409
    ok(t.put("last", last=ago(30)))
    t.pass_("warn", ago(50))
    ok(t.put("notices", rows=[{"who": w["m"], "on": ago(49), "how": "By hand", "got": ago(49)}]))
    k = ok(t.post("take/meeting", on=ago(28)))["meeting"]
    fill(c, w, k)
    assert t.post("time", really=True, until=ago(20)).status_code == 403
    ok(t.post("time", "okay", really=True, until=ago(20)))
    d = t.get()
    assert d["until"] == ago(20) and d["take"] is None
    m = ok(c.get(f"/api/roc/meetings/{k}", headers=w["see"]))
    assert "is extended to" in str(m["data"]["items"]) and m["held"]
    assert "only after that day" in t.post("take/meeting", on=ago(22)).json()["detail"]
    t.pass_("take", ago(18))
    assert t.get()["lost"][0]["shares"] == 2000
    ok(t.put("money", rows=[{"who": w["m"], "on": ago(12), "amount": 5000}]))
    assert not t.get()["enter"]  # the shares are forfeited: the money only counts for cancelling
    ok(t.put("fates", rows=[{"who": w["m"], "what": "cancel"}]))
    t.pass_("after", ago(10))
    assert "cancelled" in t.paper("holder") and "Forfeiture cancelled" in t.paper("entry")
    got = ok(c.get(f"/api/roc/clients/{w['co']}", headers=w["see"]))
    assert "Forfeiture cancelled" in str(got)
    again = Tools(c, w).get()
    assert [x["shares"] for x in again["part_paid"]] == [1000]  # only Kiran's are still partly paid


def test_changed_and_taken_back_by_a_super_admin(c, h):  # noqa: F811
    w = firm(c, h, "Callfour Foods Private Limited")
    t = Tools(c, w)
    b, n, k = t.forfeited()
    assert t.save(name="second call").status_code == 403 and t.save("admin", name="second call").status_code == 400  # no reason
    ok(t.save("admin", WHY, name="second call"))
    d = t.get()
    assert d["marks"] == {"board": "passed", "paid": "passed", "warn": "passed", "take": "passed"} and d["edited"]["why"] == WHY
    assert "Second call" in d["title"] and "second call" in str(ok(c.get(f"/api/roc/meetings/{b}", headers=w["see"]))["data"]["items"])
    # the amount: Kiran then has not paid in full, or paid too much
    assert t.save("admin", WHY, each="2").status_code >= 400
    assert t.get()["marks"]["take"] == "passed"
    # another day for the forfeiture meeting
    m = ok(c.get(f"/api/roc/meetings/{k}", headers=w["see"]))
    move = lambda mid, x, on: c.put(f"/api/roc/meetings/{mid}", headers=w["admin"], json={"on": on, "data": x["data"], "edit_reason": WHY, "why": WHY})  # noqa: E731
    assert move(k, m, ago(26)).status_code >= 400
    r = move(k, m, ago(19))
    assert r.status_code == 200, r.text
    d = t.get()
    assert d["marks"]["take"] == "passed" and d["take"]["on"] == ago(19) and d["lost"][0]["shares"] == 2000
    # taken back, the last one first
    assert t.post("warn/undo", "admin", reason=WHY).status_code == 409 and t.post("take/undo", "okay", reason=WHY).status_code == 403
    ok(t.post("take/undo", "admin", reason=WHY))
    d = t.get()
    assert "take" not in d["marks"] and d["cancelled"] == WHY
    ok(t.post("take/decide", "okay", really=True, passed=False))
    assert t.get()["state"]["text"] == "Not forfeited"
    assert ok(c.get(f"/api/roc/calls/{t.i}", headers=w["see"]))["delete"]
    x = c.request("DELETE", t.at, headers=w["admin"], json={"reason": WHY, "why": WHY})
    assert x.status_code == 200, x.text
    assert c.get(t.at, headers=w["see"]).status_code == 404


def test_open_work_and_papers_kept(c, h):  # noqa: F811
    w = firm(c, h, "Callfive Foods Private Limited")
    t = Tools(c, w)
    ok(t.save(table_f=False, each="2.50", read=True, pay_by=ago(1), by=w["a"]))
    assert "article on" in str(t.get()["checks"])
    assert c.post(f"{t.at}/files/call", headers=w["make"], files={"file": ("x.pdf", PDF, "application/pdf")}).status_code == 200
    assert c.post(f"{t.at}/files/nope", headers=w["make"], files={"file": ("x.pdf", PDF, "application/pdf")}).status_code == 404
    ok(t.save(table_f=True))
    mid = ok(t.post("board/meeting", on=ago(20)))["meeting"]
    fill(c, w, mid)
    ok(t.post("board/decide", "okay", really=True, passed=False))
    d = t.get()
    assert d["state"]["text"] == "No call" and not d["papers"]
    u = Tools(c, w)
    assert c.delete(u.at, headers=w["make"]).status_code == 200
    assert date.fromisoformat(ago(0))


def test_two_who_did_not_pay(c, h):  # noqa: F811
    """One holding goes to another person, the other forfeiture is cancelled, at one meeting."""
    w = firm(c, h, "Callsix Foods Private Limited")
    t = Tools(c, w)
    ok(t.save(each="2.50", pay_by=ago(60), read=True, by=w["a"]))
    t.pass_("board", ago(90))
    ok(t.put("last", last=ago(25)))
    n = t.pass_("warn", ago(50))
    said = str(ok(c.get(f"/api/roc/meetings/{n}", headers=w["see"]))["told"])
    assert "on each of the following, to pay what is due: Kiran Sample (Folio" in said and "; Meena Sample (Folio" in said
    ok(t.put("notices", rows=[{"who": w[i], "on": ago(49), "got": ago(45)} for i in "km"]))
    t.pass_("take", ago(20))
    d = t.get()
    assert [x["shares"] for x in d["lost"]] == [1000, 2000] and sum(x["after"] for x in d["holders"]) == 10000
    ok(t.put("money", rows=[{"who": w["m"], "on": ago(12), "amount": 5000}]))
    ok(t.put("fates", rows=[{"who": w["k"], "what": "reissue", "to": w["r"], "price": "2.50", "paid": 10, "on": ago(11)}, {"who": w["m"], "what": "cancel"}]))
    t.pass_("after", ago(10))
    d = t.get()
    assert len({x["cert"] for x in d["went"]}) == 2 and {x["name"] for x in d["went"]} == {"Ravi Sample", "Meena Sample"} and len(d["certs"]) == 2
    ok(t.post("after/undo", "admin", reason=WHY))
    assert "after" not in t.get()["marks"]
    ok(t.post("after/decide", "okay", really=True))
    ok(t.put("fates", "admin", rows=[{"who": w["k"], "what": "reissue", "to": w["r"], "price": 3, "paid": 10, "on": ago(11)}, {"who": w["m"], "what": "cancel"}], edit_reason=WHY))
    d = t.get()
    assert d["marks"]["after"] == "passed" and len(d["certs"]) == 2 and "3,000" in t.paper("transfer")
