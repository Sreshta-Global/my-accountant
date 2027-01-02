"""ROC > Compliances > Share transfer: a sale, a gift, and after a death. Made-up names."""

import io
import zipfile
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from app.roc import deals as dl
from tests.test_roc import (  # noqa: F401  (c is the module's client fixture)
    START,
    c,
    login,
    person,
    put,
    text,
)
from tests.test_roc_year import words

TODAY = date.today()
ago = lambda n: str(TODAY - timedelta(days=n))  # noqa: E731
PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF"


def test_numbers_and_dates():
    assert dl.number(840000) == "Eight lakh forty thousand" and dl.number("10.50") == "Ten and paise fifty"
    assert dl.month(date(2027, 1, 31)) == date(2027, 2, 28) and dl.month(date(2026, 12, 15)) == date(2027, 1, 15) and dl.month(date(2026, 11, 30)) == date(2026, 12, 30)


@pytest.fixture(scope="module")
def w(c):  # noqa: F811
    h = login(c, "admin@sreshta.local")
    cid = c.post("/api/admin/clients", headers=h, json={"name": "Deal Foods Private Limited"}).json()["id"]
    made = {"admin": h, "co": cid}
    for who, can in (("see", ["bills:view"]), ("make", ["bills:view", "bills:prepare"])):
        uid = c.post("/api/admin/users", headers=h, json={"name": who, "email": f"{who}@deal.test", "password": "Something-1234"}).json()["id"]
        assert c.put(f"/api/admin/users/{uid}/grants", headers=h, json={"client_id": cid, "permissions": can}).status_code == 200
        made[who] = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": f"{who}@deal.test", "password": "Something-1234"}).json()["token"]}
    assert c.put(f"/api/roc/clients/{cid}", headers=h, json=START).status_code == 200
    a, b, m = (person(c, h, cid, n, din=d, father="Parent Sample", address="2 Sample Street", occupation="Business", pan=f"AAAP{n[0]}2222A") for n, d in (("Asha Sample", "00000001"), ("Bala Sample", "00000002"), ("Meena Sample", "")))
    r = person(c, h, cid, "Ravi Sample", address="4 Sample Street")
    put(c, made, cid, "capital", "2020-05-01", rows=[{"cls": "Equity", "face": 10, "shares": 20000}])
    assert c.post(f"/api/roc/clients/{cid}/transfers", headers=made["make"]).status_code == 409  # nobody has shares yet
    put(c, made, cid, "allot", "2020-05-01", how="subscribed", cls="Equity", lines=[{"to": i, "shares": 5000} for i in (a, b, m)])
    for i in (a, b):
        put(c, made, cid, "director_in", "2020-05-01", who=i, post="Director")
    return {**made, "a": a, "b": b, "m": m, "r": r}


def tools(c, w):  # noqa: F811
    ok = lambda r: (r.status_code == 200 or pytest.fail(r.text)) and r.json()  # noqa: E731
    new = lambda: ok(c.post(f"/api/roc/clients/{w['co']}/transfers", headers=w["make"]))["id"]  # noqa: E731
    get = lambda i: ok(c.get(f"/api/roc/transfers/{i}", headers=w["see"]))  # noqa: E731
    save = lambda i, who="make", **x: c.put(f"/api/roc/transfers/{i}", headers=w[who], json={**get(i)["deal"], **x})  # noqa: E731
    post = lambda i, what, who="make", **x: c.post(f"/api/roc/transfers/{i}/{what}", headers=w[who], json=x)  # noqa: E731
    return ok, new, get, save, post


def fill(c, w, mid, **more):  # noqa: F811
    """The attendance and times of the meeting."""
    m = c.get(f"/api/roc/meetings/{mid}", headers=w["see"]).json()
    d = {**m["data"], "chair": w["a"], "start": "11:00", "end": "11:30", "notice_by": w["a"], "notice_on": str(date.fromisoformat(m["on"]) - timedelta(days=8)), **more}
    r = c.put(f"/api/roc/meetings/{mid}", headers=w["make"], json={"on": m["on"], "data": d})
    assert r.status_code == 200, r.text
    return m


def paper(c, w, i, key, kind="pdf"):  # noqa: F811
    r = c.get(f"/api/roc/transfers/{i}/papers/{key}.{kind}", headers=w["see"])
    assert r.status_code == 200, r.text
    return text(r.content) if kind == "pdf" else words(r.content)


def test_a_sale_from_the_offer_to_the_certificate(c, w):  # noqa: F811
    ok, new, get, save, post = tools(c, w)
    a, b, m, r = w["a"], w["b"], w["m"], w["r"]
    assert c.post(f"/api/roc/clients/{w['co']}/transfers", headers=w["see"]).status_code == 403
    i = new()
    d = get(i)
    assert d["deal"]["cls"] == "Equity" and d["deal"]["by"] in (a, b) and not any(x["done"] for x in d["steps"]) and d["state"]["open"]
    assert "price" in next(p for p in d["papers"] if p["key"] == "sh4")["left"]  # nothing is made up
    for bad in ({"to": 99999}, {"giver": m, "to": m}, {"cls": "Other"}, {"sh4_date": str(TODAY + timedelta(days=1))}, {"sh4_date": ago(3), "sh4_received": ago(5)}, {"nos": "x"}, {"shares": 0}, {"zz": 1}, {"price": -1}):
        assert save(i, **bad).status_code == 400, bad
    assert save(i, "see").status_code == 403
    ok(save(i, giver=m, to=r, shares=9000))
    assert any(x["ok"] is False and "5,000" in x["text"] for x in get(i)["checks"])
    ok(save(i, giver=m, to=r, shares=2000, price=840000, offer="yes", article="article 12", offer_on=ago(40), reply_by=ago(25), replied_on=ago(28), sh4_date=ago(20), sh4_received=ago(17), stamp=126, stamp_how="e-stamp", witness="Sita Sample, 9 Sample Street", abroad="no", fair={"on": ago(20), "a": 8610000, "l": 2370000}))
    d = get(i)
    assert (D(d["stamp"]), D(d["fair"]["each"]), D(d["fair"]["gap"])) == (126, 416, 0) and d["numbers"] == {"nos": "10,001 to 12,000", "cert": "4", "rest": {"3": "5"}, "old": ["3"], "folio": "4"}
    assert [x for x in d["holders"] if x[0] == "Ravi Sample"] == [["Ravi Sample", 0, 2000, "13.33%"]] and not any(x["ok"] is False for x in d["checks"] if "Ravi" not in x["text"])
    got = paper(c, w, i, "sh4")
    for x in ("FORM NO. SH-4", "FOR THE CONSIDERATION", "Eight lakh forty thousand only", "10001", "Sita Sample", "Meena Sample", "[x] Transferee is not required"):
        assert x in got, x
    got = paper(c, w, i, "offer", "docx")
    assert "under article 12" in got.lower() and "Asha Sample 1,000, Bala Sample 1,000" in got and "Rs. 420 a share" in got
    assert "416" in paper(c, w, i, "fair") and c.get(f"/api/roc/transfers/{i}/papers/letters.pdf", headers=w["see"]).status_code == 404 and c.get(f"/api/roc/transfers/{i}/papers/gift.pdf", headers=w["see"]).status_code == 404
    # under the fair value: both sides are told
    ok(save(i, price=700000))
    assert any("section 79" in x["text"] and "buyer" in x["text"] for x in get(i)["checks"]) and D(get(i)["fair"]["gap"]) == 132000
    ok(save(i, price=840000))
    # the Board
    assert post(i, "decide", "admin", really=True).status_code == 400 and post(i, "meeting", on=ago(18)).status_code == 400 and post(i, "meeting").status_code == 400
    mid = ok(post(i, "meeting", on=ago(5)))["meeting"]
    meet = get(i)["meeting"]
    assert meet["id"] == mid and "share certificate no. 4 for 2,000 equity shares, distinctive numbers 10,001 to 12,000, be issued to Ravi Sample" in meet["told"]["resolution"] and "certificate no. 5" in meet["told"]["resolution"] and "(Folio 4)" in meet["told"]["resolution"]
    assert post(i, "decide", "admin", really=True).status_code == 400  # no attendance yet
    fill(c, w, mid)
    # its item can't be put on another agenda by hand, or twice
    one = c.get(f"/api/roc/meetings/{mid}", headers=w["see"]).json()
    twice = {**one["data"], "items": [*one["data"]["items"], one["data"]["items"][-1]]}
    assert c.put(f"/api/roc/meetings/{mid}", headers=w["make"], json={"on": one["on"], "data": twice}).status_code == 400
    assert post(i, "decide", really=True).status_code == 403 and post(i, "decide", "admin", really=False).status_code == 400
    ok(post(i, "decide", "admin", really=True))
    d = get(i)
    assert " None " in paper(c, w, i, "sh4")  # the buyer had no folio when the form was signed
    assert d["decided"] == "approved" and d["locked"] and d["meeting"]["held"] and save(i, shares=1).status_code == 403 and c.delete(f"/api/roc/transfers/{i}", headers=w["make"]).status_code == 403
    assert [(x["no"], x["who"], x["shares"]) for x in d["certs"]] == [("4", "Ravi Sample", 2000), ("5", "Meena Sample", 3000)] and not d["steps"][-1]["done"] and d["steps"][-1]["by"] == str(dl.month(TODAY - timedelta(days=17)))
    rec = c.get(f"/api/roc/clients/{w['co']}", headers=w["see"]).json()
    assert next(p for p in rec["people"] if p["id"] == r)["folio"] == "4" and next(e for e in rec["events"] if e["kind"] == "transfer")["on"] == ago(5) and rec["holders"] == 4
    got = paper(c, w, i, "letters")
    assert "Folio 4" in got and "Share certificate no. 5, for the balance" in got
    # the words of the meeting stay, and the decision can't be taken out of the minutes
    one = c.get(f"/api/roc/meetings/{mid}", headers=w["see"]).json()
    assert c.put(f"/api/roc/meetings/{mid}", headers=w["admin"], json={"on": one["on"], "why": "Not needed", "data": {**one["data"], "items": one["data"]["items"][:-1]}}).status_code == 409
    assert c.post(f"/api/roc/meetings/{mid}/undo", headers=w["admin"], json={"reason": "Wrong"}).status_code == 409
    ok(c.put(f"/api/roc/clients/{w['co']}/done", headers=w["make"], json={"key": f"certs:{d['event']}", "on": str(TODAY)}))
    assert get(i)["state"]["text"] == "Finished" and post(i, "undo", "admin", reason="Wrong one").status_code == 409
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/roc/transfers/{i}/papers.zip", headers=w["see"]).content))
    names = z.namelist()
    assert len(names) == len(set(names)) and {"After the decision/Share certificate 4.pdf", "After the decision/Share certificate 5.pdf", "Before the Board meeting/Form SH-4, filled, to sign and stamp.pdf"} <= set(names) and sum("Extract" in x for x in names) == 2 and sum("minutes" in x for x in names) == 2
    assert "CERTIFIED TRUE COPY" in text(z.read(next(x for x in names if "Extract" in x and x.endswith("pdf"))))
    row = next(x for x in c.get("/api/roc/transfers", headers=w["see"]).json()["transfers"] if x["id"] == i)
    assert row["open"] is False and row["shares"] == "2,000 equity shares" and row["how"] == "Sale"
    # by mistake: the entry is cancelled, the meeting too, and the words follow the transfer again
    ok(c.delete(f"/api/roc/clients/{w['co']}/done/certs:{d['event']}", headers=w["admin"]))
    assert post(i, "undo", reason="Wrong one").status_code == 403
    ok(post(i, "undo", "admin", reason="Wrong one"))
    d = get(i)
    assert d["decided"] is None and d["cancelled"] == "Wrong one" and d["locked"] and c.get(f"/api/roc/clients/{w['co']}", headers=w["see"]).json()["holders"] == 3
    ok(c.post(f"/api/roc/meetings/{mid}/undo", headers=w["admin"], json={"reason": "Wrong one"}))
    ok(save(i, shares=1000, price=420000))
    assert "for 1,000 equity shares" in get(i)["meeting"]["told"]["resolution"]
    ok(post(i, "decide", "admin", really=True))
    assert get(i)["certs"][0]["shares"] == 1000


def test_the_article_reads_the_same_however_it_is_typed():
    for v in ("12", "article 12", "article 12 of the articles of association", "article 12 of the articles"):
        x = dl.Deal(article=v, refuse_article=v)
        assert x.article == "article 12 of the articles of association" and x.refuse_article == "article 12"
    assert dl.Deal().article == "" and dl.Deal(article="Regulation 20 of Table F").article == "Regulation 20 of Table F of the articles of association"


def test_a_gift_and_a_refusal(c, w):  # noqa: F811
    ok, new, get, save, post = tools(c, w)
    i = new()
    ok(save(i, how="gift", giver=w["a"], to=w["b"], shares=5000, relation="sister", offer="no", sh4_date=ago(90), sh4_received=ago(10), abroad="no", endorse=True, fair={"on": ago(90), "a": 1500000}))
    d = get(i)
    assert D(d["fair"]["whole"]) == 500000 and any("90" not in x["text"] and "section 92" in x["text"] for x in d["checks"]) and any(x["ok"] is False and "80 days" in x["text"] for x in d["checks"])
    assert "Nil, being a gift" in paper(c, w, i, "sh4") and "my sister" in paper(c, w, i, "gift") and "be endorsed in the name of Bala Sample" in d["words"]["resolution"]
    mid = ok(post(i, "meeting", on=ago(2)))["meeting"]
    m = fill(c, w, mid)
    assert m["data"]["items"][-1]["interested"] == [w["a"], w["b"]]  # both are Directors
    ok(save(i, board="refuse"))
    assert "reason" in post(i, "decide", "admin", really=True).json()["detail"]
    ok(save(i, board="refuse", reason="The form came late and no indemnity was given.", refuse_article="article 14"))
    ok(post(i, "decide", "admin", really=True))
    d = get(i)
    assert d["decided"] == "refused" and "is refused, for this reason" in d["meeting"]["told"]["resolution"] and not any(e["kind"] == "transfer" and e["data"]["giver"] == w["a"] for e in c.get(f"/api/roc/clients/{w['co']}", headers=w["see"]).json()["events"])
    got = paper(c, w, i, "refusal")
    assert "no indemnity was given" in got and "National Company Law Tribunal" in got and "article 14" in got
    ok(c.post(f"/api/roc/transfers/{i}/files/other", headers=w["make"], files={"file": ("letter.pdf", PDF, "application/pdf")}))
    assert get(i)["state"]["text"] == "Refused"
    ok(post(i, "undo", "admin", reason="Wrong one"))
    assert get(i)["decided"] is None


def test_after_a_death_on_a_meeting_already_held(c, w):  # noqa: F811
    ok, new, get, save, post = tools(c, w)
    i = new()
    assert save(i, how="transmission", died_on=ago(10), claim_on=ago(20)).status_code == 400
    ok(save(i, how="transmission", giver=w["b"], to=w["a"], shares=5000, died_on=ago(60), claim_on=ago(30), claims_as="heir", abroad="no"))
    got = paper(c, w, i, "claim")
    assert "the late Bala Sample" in got and "NO OBJECTION OF THE OTHER LEGAL HEIRS" in got and "INDEMNITY" in got and [p["key"] for p in get(i)["papers"]] == ["claim", "letters"]
    ok(save(i, claims_as="nominee"))
    assert "NO OBJECTION" not in paper(c, w, i, "claim") and "Form SH-13" in paper(c, w, i, "claim")
    # a meeting held before, whose minutes are not signed yet
    from app.api import roc_year as ry
    fy = ry.du.fy(ry.du.fy_of(TODAY))
    mid = ok(c.post(f"/api/roc/clients/{w['co']}/years/{fy}/meetings", headers=w["make"], json={"type": "Board", "on": ago(4)}))["id"]
    fill(c, w, mid)
    ok(c.post(f"/api/roc/meetings/{mid}/held", headers=w["admin"], json={"really": True}))
    meets = lambda who: [x["id"] for x in ok(c.get(f"/api/roc/transfers/{i}", headers=w[who]))["meetings"]]  # noqa: E731
    assert mid in meets("admin") and mid not in meets("make") and post(i, "meeting", meeting=mid).status_code == 403  # a held one is changed by a Super Admin
    ok(post(i, "meeting", "admin", meeting=mid))
    d = get(i)
    assert d["locked"] and "section 56(2)" in d["meeting"]["told"]["resolution"] and save(i, shares=10).status_code == 403
    ok(c.delete(f"/api/roc/transfers/{i}/meeting", headers=w["admin"]))
    ok(save(i, proof="Form SH-13 dated 1 May 2021"))
    ok(post(i, "meeting", "admin", meeting=mid))
    ok(post(i, "decide", "admin", really=True))
    d = get(i)
    assert d["decided"] == "approved" and "Form SH-13 dated 1 May 2021" in d["meeting"]["told"]["minutes"] and d["certs"][0]["who"] == "Asha Sample" and "YOUR" not in paper(c, w, i, "letters")
    assert c.get(f"/api/roc/clients/{w['co']}", headers=w["see"]).json()["holders"] == 3


def test_demat_strangers_and_delete(c, w):  # noqa: F811
    ok, new, get, save, post = tools(c, w)
    put(c, w, w["co"], "demat", str(TODAY), who=w["r"], cls="Equity")
    i = new()
    ok(save(i, giver=w["r"], to=w["a"], shares=10, price=100))
    assert any(x["ok"] is False and "in demat" in x["text"] for x in get(i)["checks"])
    f = ok(c.post(f"/api/roc/transfers/{i}/files/sh4", headers=w["make"], files={"file": ("x.pdf", PDF, "application/pdf")}))["id"]
    assert c.delete(f"/api/roc/transfers/{i}", headers=w["make"]).status_code == 403 and c.delete(f"/api/roc/files/{f}", headers=w["admin"]).status_code == 200
    mid = ok(post(i, "meeting", on=str(TODAY)))["meeting"]
    ok(c.delete(f"/api/roc/transfers/{i}", headers=w["make"]))
    assert all(x["work"] is None for x in c.get(f"/api/roc/meetings/{mid}", headers=w["see"]).json()["data"]["items"]) and c.get(f"/api/roc/transfers/{i}", headers=w["see"]).status_code == 404
    other = c.post("/api/admin/clients", headers=w["admin"], json={"name": "Deal Other Private Limited"}).json()["id"]
    assert c.post(f"/api/roc/clients/{other}/transfers", headers=w["make"]).status_code == 403
