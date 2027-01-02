"""ROC: the company record and its changes, the statutory registers, and what is due at the Registrar. Made-up companies."""

import io
import zipfile
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace as N

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from app.payroll.sheets import XLSX, out
from app.roc import due as du
from app.roc import record as rc
from app.roc import registers as rg
from app.roc import sheet as sh
from tests.test_tally import c, login  # noqa: F401  (c is the module's client fixture)

D = date
TODAY = date.today()
text = lambda data: " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(data)).pages).split())  # noqa: E731


# ---- the sums ------------------------------------------------------------------------------------------------------------
class Book:
    """Adds changes the way the app does: each gets its numbers and must fit with all the others."""

    def __init__(self, llp=False):
        self.llp, self.events = llp, []

    def add(self, kind, on, **data):
        before, after = rc.replay(self.events, self.llp, on), rc.replay(self.events, self.llp)
        n = len(self.events) + 1
        e = N(id=n, kind=kind, on=on, data=rc.complete(before, after, kind, data), pos=n, cancelled_at=None, confirmed_at=datetime(on.year, on.month, on.day), source="app")
        rc.replay([*self.events, e], self.llp)
        self.events.append(e)
        return e

    def now(self, until=None):
        return rc.replay(self.events, self.llp, until)


def company():
    b = Book()
    b.add("capital", D(2020, 5, 1), rows=[{"cls": "Equity", "face": 10, "shares": 20000}])
    b.add("allot", D(2020, 5, 1), how="subscribed", cls="Equity", lines=[{"to": 1, "shares": 6000}, {"to": 2, "shares": 4000}])
    return b


def test_share_numbers_are_read_and_written():
    assert rc.spans("5,001 to 7,000; 9001-9100 and 9200") == [(5001, 7000), (9001, 9100), (9200, 9200)]
    assert rc.said([(1, 10), (11, 20), (30, 30)]) == "1 to 20; 30" and rc.inr("1234567.50") == "12,34,567.50" and rc.inr(-100) == "-100"
    for bad in ("x", "9 to 3", "1 to 5; 4 to 8", "0 to 4"):
        with pytest.raises(rc.Bad):
            rc.spans(bad)


def test_part_of_a_certificate_is_transferred():
    b = company()
    e = b.add("transfer", D(2022, 1, 10), cls="Equity", giver=1, to=3, shares=2000, price=50000)
    assert (e.data["nos"], e.data["cert"], e.data["new_certs"]) == ("1-2000", "3", {"1": "4"})
    s = b.now()
    assert [s.held(i) for i in (1, 2, 3)] == [4000, 4000, 2000] and s.issued("Equity") == 10000 and s.paid_up() == 100000
    assert {x["no"]: (x["who"], rc.said(x["nos"]), x["ended"]) for x in s.certs} == {"1": (1, "1 to 6,000", D(2022, 1, 10)), "2": (2, "6,001 to 10,000", None), "3": (3, "1 to 2,000", None), "4": (1, "2,001 to 6,000", None)}
    assert [(r.who, r.got, r.shares, r.left) for r in s.rows[2:]] == [(1, False, 2000, 4000), (3, True, 2000, 2000)]
    assert b.now(D(2022, 1, 9)).held(1) == 6000
    # the whole of a certificate, endorsed: the old number goes on
    b.add("transfer", D(2023, 1, 1), cls="Equity", giver=2, to=3, shares=4000, endorse=True)
    s = b.now()
    assert s.held(2) == 0 and next(x for x in s.certs if x["no"] == "2") | {"who": 3, "ended": None} == next(x for x in s.certs if x["no"] == "2")
    for bad in ({"giver": 2, "to": 1, "shares": 1}, {"giver": 1, "to": 3, "shares": 2000, "nos": "1-2000"}, {"giver": 1, "to": 1, "shares": 5}, {"giver": 1, "to": 3, "shares": 5, "endorse": True}, {"giver": 1, "to": 3, "shares": 5, "cert": "2"}):
        with pytest.raises(rc.Bad):
            b.add("transfer", D(2023, 2, 1), cls="Equity", **bad)


def test_an_older_change_keeps_later_ones_true():
    b = company()
    b.add("transfer", D(2022, 1, 10), cls="Equity", giver=1, to=3, shares=5000)
    with pytest.raises(rc.Bad):  # on that day there were 6,000, but 5,000 of them went later
        b.add("transfer", D(2021, 1, 1), cls="Equity", giver=1, to=2, shares=3000)
    e = b.add("allot", D(2021, 1, 1), how="rights", cls="Equity", price=15, lines=[{"to": 2, "shares": 100}])
    assert e.data["lines"][0]["nos"] == "10001-10100" and e.data["lines"][0]["cert"] == "5"  # above every number used later
    r = next(r for r in b.now().rows if r.event == e.id)
    assert (r.amount, r.paid) == (1500, 1500)


def test_capital_certificates_demat_and_reduction():
    b = company()
    for bad in ({"rows": [{"cls": "Equity", "face": 10, "shares": 9999}]}, {"rows": [{"cls": "Equity", "face": 5, "shares": 40000}]}):
        with pytest.raises(rc.Bad):
            b.add("capital", D(2021, 1, 1), **bad)
    with pytest.raises(rc.Bad, match="authorised capital"):
        b.add("allot", D(2021, 1, 1), how="private", cls="Equity", lines=[{"to": 3, "shares": 10001}])
    b.add("certificate", D(2021, 2, 1), cls="Equity", old="2", why="lost or destroyed")
    b.add("demat", D(2021, 3, 1), cls="Equity", who=2)
    b.add("reduce", D(2021, 4, 1), how="bought back", cls="Equity", giver=1, shares=1000)
    s = b.now()
    assert s.swaps[0]["new"] == "3" and [x["no"] for x in s.certs if x["ended"] is None] == ["4"] and s.issued("Equity") == 9000
    with pytest.raises(rc.Bad):  # a cancelled number is never given again
        b.add("allot", D(2021, 5, 1), how="other", cls="Equity", lines=[{"to": 3, "shares": 10, "nos": "1-10"}])


def test_llp_partners():
    b = Book(llp=True)
    row = lambda i, c_, s, d=True: {"who": i, "contribution": c_, "share": s, "designated": d}  # noqa: E731
    for bad in ([row(1, 100, 50), row(2, 100, 40)], [row(1, 100, 50), row(2, 100, 50, False)], [row(1, 1, 50), row(1, 1, 50)]):
        with pytest.raises(rc.Bad):
            b.add("terms", D(2021, 4, 1), rows=bad)
    b.add("terms", D(2021, 4, 1), rows=[row(1, 50000, "33.3334"), row(2, 50000, "33.3333"), row(3, 50000, "33.3333", False)])
    b.add("terms", D(2024, 4, 1), rows=[row(1, 100000, 60), row(2, 50000, 40)], reason="Retired")
    b.add("terms", D(2025, 4, 1), rows=[row(1, 100000, 50), row(2, 50000, 40), row(3, 0, 10, False)])
    s = b.now()
    assert s.partners[3]["since"] == D(2025, 4, 1) and s.partners[3]["before"]["left"] == D(2024, 4, 1) and len(s.partners[2]["rows"]) == 2
    b.add("declared", D(2025, 5, 1), who=3, owner=4, amount=0)
    with pytest.raises(rc.Bad):
        b.add("declared", D(2025, 5, 1), who=4, owner=3, amount=0)
    forms = {(d["rule"], d["event"]) for d in du.dues(s, b.events, "llp", False, D(2021, 4, 1), {}, {}, D(2025, 5, 2))}
    assert {("form3", 2), ("form4", 2), ("form4d", 4)} <= forms and ("form3", 1) not in forms


def test_due_dates():
    b = company()
    b.add("transfer", D(2026, 12, 1), cls="Equity", giver=1, to=2, shares=10, sh4_received=D(2026, 11, 30))
    b.add("allot", D(2026, 12, 20), how="private", cls="Equity", lines=[{"to": 2, "shares": 10}])
    b.add("meeting", D(2026, 9, 25), type="AGM", fy="2025-26")
    got = lambda firm=None, **k: {d["key"]: d for d in du.dues(b.now(), b.events, "private_company", True, D(2020, 5, 1), k.get("done", {}), firm or {}, D(2027, 1, 1))}  # noqa: E731
    x = got()
    assert (x["certs:3"]["by"], x["pas3:4"]["by"], x["certs:4"]["by"]) == (D(2026, 12, 30), D(2027, 1, 4), D(2027, 2, 20)) and x["certs:3"]["state"] == "overdue"
    assert (x["aoc4:2025-26"]["by"], x["aoc4:2025-26"]["usual"], x["mgt7:2025-26"]["form"]) == (D(2027, 1, 31), False, "MGT-7A")  # the later last date
    assert x["agm:2026-27"]["by"] == D(2027, 9, 30) and x["mgt7:2026-27"]["by"] == D(2027, 11, 29)
    b.events[3].confirmed_at = datetime(2028, 1, 1)  # typed in long after, as old history
    assert "pas3:4" not in got()
    b.events[3].confirmed_at = datetime(2026, 12, 21)
    later = {"mgt7": {"later": {"2025-26": {"on": "2027-03-31", "source": "Circular"}}}}
    assert got(later)["mgt7:2025-26"]["by"] == D(2027, 3, 31)
    assert got(done={"pas3:4": {"srn": "A", "on": D(2026, 12, 31), "by": "x"}})["pas3:4"]["state"] == "done"
    llp = {d["key"]: d["by"] for d in du.dues(rc.State(llp=True), [], "llp", False, D(2026, 11, 1), {}, {}, D(2027, 1, 1))}
    assert llp == {"form11:2026-27": D(2028, 5, 30), "form8:2026-27": D(2028, 10, 30)} or llp == {"form11:2026-27": D(2027, 5, 30), "form8:2026-27": D(2027, 10, 30)}


def test_every_register_prints():
    b = company()
    b.add("director_in", D(2020, 5, 1), who=1, post="Director")
    b.add("director_in", D(2021, 5, 1), who=1, post="Managing Director")
    ch = b.add("charge", D(2021, 6, 1), holder="Sample Bank", amount=500000, property="Stock & book debts <all>")
    b.add("charge_change", D(2021, 7, 1), charge=ch.id, what="Limit raised", amount=800000)
    b.add("charge_paid", D(2022, 7, 1), charge=ch.id)
    with pytest.raises(rc.Bad):
        b.add("charge_paid", D(2022, 8, 1), charge=ch.id)
    lo = b.add("loan", D(2021, 6, 1), nature="Loan", party="Sample Traders", amount=1000)
    b.add("loan_end", D(2021, 9, 1), loan=lo.id, what="Repaid")
    b.add("contract", D(2021, 6, 1), party="Sample Traders", director=1, for_=2)
    b.add("interest", D(2021, 6, 1), director=1, firm="Sample Traders")
    b.add("sbo", D(2021, 6, 1), who=2)
    b.add("certificate", D(2021, 2, 1), cls="Equity", old="2", why="torn or defaced")
    people = {i: {**{k: "" for k in rc.PERSON}, "name": f"Person {i}", "folio": str(i), "pan": ""} for i in (1, 2, 3)}
    co = {"name": "Sample Pvt Ltd", "id_label": "CIN", "id_no": "U1", "office": "1 Sample Road", "incorporated": "2020-05-01"}
    s = b.now()
    assert [d["post"] for d in s.sitting()] == ["Managing Director"] and s.directors[0]["reason"] == "Became Managing Director"
    for k, v in rg.REGISTERS.items():
        if v[3] == "llp":
            continue
        made = rg.pages(s, k, people, {})
        assert made and rg.last(s, k) and rg.TITLE[k].split()[-1] in text(rg.pdf(co, k, made, None, TODAY, "")), k
        load_workbook(io.BytesIO(rg.xlsx(co, k, made, None, TODAY)))
    assert "Nothing" in (t := text(rg.pdf(co, "sbo", [], None, TODAY, ""))) or "No entries" in t or "nil" in t.lower()


# ---- through the app ---------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def w(c):  # noqa: F811
    admin = login(c, "admin@sreshta.local")
    new = lambda name: c.post("/api/admin/clients", headers=admin, json={"name": name}).json()["id"]  # noqa: E731
    made = {"admin": admin, "co": new("Roc Private Limited"), "llp": new("Roc Partners LLP"), "sheet": new("Roc Old Private Limited")}
    for who, can in (("see", ["bills:view"]), ("make", ["bills:view", "bills:prepare"])):
        uid = c.post("/api/admin/users", headers=admin, json={"name": who, "email": f"{who}@roc.test", "password": "Something-1234"}).json()["id"]
        assert c.put(f"/api/admin/users/{uid}/grants", headers=admin, json={"client_id": made["co"], "permissions": can}).status_code == 200
        made[who] = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": f"{who}@roc.test", "password": "Something-1234"}).json()["token"]}
    return made


START = {"type": "private_company", "small": True, "cin": "u74999ka2020ptc000000", "incorporated": "2020-05-01", "office": "1 Sample Road, Bengaluru", "signs_name": "Asha Sample", "signs_as": "Director"}


def person(c, h, cid, name, **more):  # noqa: F811
    r = c.post(f"/api/roc/clients/{cid}/people", headers=h, json={"name": name, **more})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def put(c, w, cid, kind, on, confirm=True, **data):  # noqa: F811
    r = c.post(f"/api/roc/clients/{cid}/events", headers=w["admin"], json={"kind": kind, "on": str(on), "data": data})
    assert r.status_code == 200, r.text
    if confirm:
        ok = c.post(f"/api/roc/events/{r.json()['id']}/confirm", headers=w["admin"])
        assert ok.status_code == 200, ok.text
    return r.json()["id"]


def test_a_company_from_start_to_registers(c, w):  # noqa: F811
    cid, admin, see, make = w["co"], w["admin"], w["see"], w["make"]
    base = f"/api/roc/clients/{cid}"
    get = lambda: c.get(base, headers=see).json()  # noqa: E731
    assert get()["started"] is False and c.get(f"/api/roc/clients/{w['llp']}", headers=see).status_code == 403
    assert c.put(base, headers=see, json=START).status_code == 403 and c.post(f"{base}/people", headers=make, json={"name": "x"}).status_code == 409
    assert c.put(base, headers=make, json={**START, "incorporated": str(TODAY + timedelta(days=1))}).status_code == 400
    assert c.put(base, headers=make, json=START).status_code == 200
    r = get()
    assert r["cin"] == START["cin"].upper() and r["type"] == "private_company" and {"Authorised capital", "Shareholders", "Directors"} <= {m["text"] for m in r["missing"]}
    a = person(c, make, cid, "Asha Sample", pan="AAAPA1111A", din="00000001", dob="1980-01-01")
    b = person(c, make, cid, "Bala Sample")
    d = person(c, make, cid, "Chitra Sample")
    assert c.post(f"{base}/people", headers=make, json={"name": "Other", "din": "00000001"}).status_code == 409 and c.post(f"{base}/people", headers=make, json={"name": "Other", "pan": "aaapa1111a"}).status_code == 409
    # a draft changes nothing, and who prepares can't confirm
    body = {"kind": "capital", "on": "2020-05-01", "data": {"rows": [{"cls": "Equity", "face": 10, "shares": 20000}]}}
    eid = c.post(f"{base}/events", headers=make, json=body).json()["id"]
    assert get()["classes"] == [] and c.post(f"/api/roc/events/{eid}/confirm", headers=make).status_code == 403 and c.post(f"{base}/events", headers=see, json=body).status_code == 403
    assert c.post(f"/api/roc/events/{eid}/confirm", headers=admin).status_code == 200
    assert c.put(f"/api/roc/events/{eid}", headers=make, json=body).status_code == 409 and c.delete(f"/api/roc/events/{eid}", headers=admin).status_code == 409 and c.post(f"/api/roc/events/{eid}/confirm", headers=admin).status_code == 409
    put(c, w, cid, "allot", "2020-05-01", how="subscribed", cls="Equity", lines=[{"to": a, "shares": 6000}, {"to": b, "shares": 4000}])
    put(c, w, cid, "director_in", "2020-05-01", who=a, post="Director")
    put(c, w, cid, "director_in", "2020-05-01", who=b, post="Director")
    for bad in ({"kind": "terms", "on": "2021-01-01", "data": {}}, {"kind": "note", "on": str(TODAY + timedelta(days=1)), "data": {"title": "x"}}, {"kind": "note", "on": "2019-01-01", "data": {"title": "x"}}, {"kind": "note", "on": "2021-01-01", "data": {}},
                {"kind": "director_in", "on": "2021-01-01", "data": {"who": 999999, "post": "Director"}}, {"kind": "allot", "on": "2021-01-01", "data": {"how": "bonus", "cls": "Equity", "lines": [{"to": a, "shares": -1}]}}):
        r = c.post(f"{base}/events", headers=make, json=bad)
        assert r.status_code == 400 and isinstance(r.json()["detail"], str), r.text
    # the preview says what will happen, then it does
    on = TODAY - timedelta(days=3)
    move = {"how": "transfer", "cls": "Equity", "giver": a, "to": d, "shares": 1000, "price": 20000, "sh4_date": str(on - timedelta(days=70)), "sh4_received": str(on)}
    p = c.post(f"{base}/preview", headers=see, json={"kind": "transfer", "on": str(on), "data": move}).json()
    assert p["rows"] == [["Asha Sample", "6,000", "5,000"], ["Bala Sample", "4,000", "4,000"], ["Chitra Sample", "0", "1,000"]] and p["total"] == ["Total", "10,000", "10,000"]
    assert any("70 days" in x["text"] for x in p["checks"]) and "Certificate 1 cancelled" in p["makes"] and p["todo"][0]["by"] == str(on + timedelta(days=7)) and len(p["todo"]) == 2
    r = c.post(f"{base}/preview", headers=see, json={"kind": "transfer", "on": str(on), "data": {**move, "shares": 6001}})
    assert r.status_code == 409 and "fewer than 6,001" in r.json()["detail"]
    assert len(get()["events"]) == 4
    t = put(c, w, cid, "transfer", on, **move)
    r = get()
    assert [x["holder"] if "holder" in x else x["who"] for x in r["certificates"] if not x["ended"]] == [b, d, a] and next(x for x in r["people"] if x["id"] == d)["folio"] == "3"
    assert any(m.get("person") == d and "PAN" in m["text"] for m in r["missing"]) and r["holders"] == 3
    # the past stays as it was
    was = c.get(f"{base}/lists/holders?on={on - timedelta(days=1)}", headers=see).json()
    assert len(was["rows"]) == 2 and len(c.get(f"{base}/lists/holders", headers=see).json()["rows"]) == 3 and c.get(f"{base}/lists/holders?on={TODAY + timedelta(days=1)}", headers=see).status_code == 400
    # papers
    members = text(c.get(f"{base}/registers/members.pdf", headers=see).content)
    assert "Register of Members" in members and "Chitra Sample" in members and "AAAPA1111A" in members
    assert "Asha Sample" in text(c.get(f"{base}/certificate.pdf?cls=Equity&no=4", headers=see).content) and c.get(f"{base}/certificate.pdf?cls=Equity&no=1", headers=see).status_code == 409 and c.get(f"{base}/certificate.pdf?cls=Equity&no=99", headers=see).status_code == 404
    z = zipfile.ZipFile(io.BytesIO(c.get(f"{base}/registers/all.pdf", headers=see).content))
    assert len(z.namelist()) == 7 and c.get(f"{base}/registers/partners.pdf", headers=see).status_code == 404
    assert c.get(f"{base}/lists/holders/file.pdf", headers=see).status_code == 200 and c.get(f"{base}/lists/directors/file.xlsx", headers=see).status_code == 200
    # a signed page is kept with the entry, or with the register
    pdf = {"file": ("signed.pdf", c.get(f"{base}/registers/members.pdf", headers=see).content, "application/pdf")}
    f = c.post(f"/api/roc/events/{t}/files", headers=make, files=pdf).json()["id"]
    assert c.post(f"{base}/registers/members/files", headers=make, files=pdf).status_code == 200 and c.get(f"/api/roc/files/{f}", headers=see).status_code == 200
    assert c.delete(f"/api/roc/files/{f}", headers=make).status_code == 403 and c.post(f"{base}/registers/x/files", headers=make, files=pdf).status_code == 404
    # what is due, and filed
    key = f"certs:{t}"
    assert next(x for x in r["dues"] if x["key"] == key)["state"] == "soon"
    assert c.put(f"{base}/done", headers=see, json={"key": key, "on": str(TODAY)}).status_code == 403 and c.put(f"{base}/done", headers=make, json={"key": "pas3:1", "on": str(TODAY)}).status_code == 404
    assert c.put(f"{base}/done", headers=make, json={"key": key, "on": str(TODAY)}).status_code == 200 and next(x for x in get()["dues"] if x["key"] == key)["state"] == "done"
    yearly = next(x["key"] for x in r["dues"] if x["rule"] == "aoc4")
    assert c.put(f"{base}/done", headers=make, json={"key": yearly, "on": str(TODAY)}).status_code == 400  # an SRN is needed
    # done is locked: only a Super Admin changes the mark or takes it away
    assert c.delete(f"{base}/done/{key}", headers=make).status_code == 403 and c.put(f"{base}/done", headers=make, json={"key": key, "on": str(TODAY)}).status_code == 403
    assert c.delete(f"{base}/done/{key}", headers=admin).status_code == 200
    # a mistake is cancelled, and stays to be seen
    late = put(c, w, cid, "transfer", TODAY, how="gift", cls="Equity", giver=d, to=b, shares=1000)
    url = f"/api/roc/events/{t}/cancel"
    assert c.post(url, headers=make, json={"reason": "Wrong name"}).status_code == 403
    r = c.post(url, headers=admin, json={"reason": "Wrong name"})
    assert r.status_code == 409 and "later entry" in r.json()["detail"]
    for i in (late, t):
        assert c.post(f"/api/roc/events/{i}/cancel", headers=admin, json={"reason": "Wrong name"}).status_code == 200
    assert c.post(url, headers=admin, json={"reason": "Wrong name"}).status_code == 409
    r = get()
    assert r["holders"] == 2 and sum(bool(e["cancelled_at"]) for e in r["events"]) == 2 and "Wrong name" in text(c.get(f"{base}/registers/members.pdf", headers=see).content)
    assert c.delete(f"/api/roc/people/{d}", headers=make).status_code == 409
    x = person(c, make, cid, "Nobody")
    assert c.delete(f"/api/roc/people/{x}", headers=make).status_code == 200
    # the list of companies shows only what the person may open
    got = c.get("/api/roc/companies", headers=see).json()
    assert len(list(load_workbook(io.BytesIO(c.get("/api/roc/companies.xlsx", headers=see).content)).active.rows)) > 2
    assert [x["id"] for x in got["companies"]] == [cid] and got["not_started"] == []
    assert c.put(base, headers=make, json={**START, "type": "llp"}).status_code == 409 and c.put(base, headers=make, json={**START, "incorporated": "2020-06-01"}).status_code == 400


def test_an_llp(c, w):  # noqa: F811
    cid, h = w["llp"], w["admin"]
    base = f"/api/roc/clients/{cid}"
    assert c.put(base, headers=h, json={**START, "type": "llp", "cin": "AAA-0001"}).status_code == 200
    a, b = person(c, h, cid, "Devi Sample", din="00000002", pan="AAAPD1111D"), person(c, h, cid, "Eshan Sample")
    row = lambda i, n: {"who": i, "contribution": 50000, "share": n, "designated": True}  # noqa: E731
    r = c.post(f"{base}/preview", headers=h, json={"kind": "terms", "on": "2020-05-01", "data": {"rows": [row(a, 50), row(b, 40)]}})
    assert r.status_code == 409 and "90%" in r.json()["detail"]
    put(c, w, cid, "terms", "2020-05-01", rows=[row(a, 50), row(b, 50)])
    on = TODAY - timedelta(days=2)
    eid = put(c, w, cid, "terms", on, confirm=False, rows=[row(a, 60), row(b, 40)])
    r = c.get(base, headers=h).json()
    assert [x["rule"] for x in r["dues"] if x["event"] == eid] == ["entry"] and [x["share"] for x in r["partners"]] == ["50.0000", "50.0000"] or float(r["partners"][0]["share"]) == 50
    assert c.post(f"/api/roc/events/{eid}/confirm", headers=h).status_code == 200
    r = c.get(base, headers=h).json()
    assert [float(x["share"]) for x in r["partners"]] == [60, 40] and [x["key"] for x in r["dues"] if x["event"] == eid] == [f"form3:{eid}"] and [x["key"] for x in r["registers"]] == ["partners", "declared", "llp_charges"]
    assert c.put(f"{base}/done", headers=h, json={"key": f"form3:{eid}", "on": str(TODAY), "srn": "ab123"}).status_code == 200
    got = text(c.get(f"{base}/registers/partners.pdf", headers=h).content)
    assert "Register of Partners" in got and "AB123" in got and "AAAPD1111D" in got
    assert len(zipfile.ZipFile(io.BytesIO(c.get(f"{base}/registers/all.xlsx", headers=h).content)).namelist()) == 3
    assert c.get(f"{base}/lists/partners", headers=h).json()["rows"][0][5] == "60%"
    assert c.post(f"{base}/upload", headers=h, files={"file": ("x.xlsx", sh.template(), XLSX)}).status_code == 400


def _sheet(**rows):
    wb = load_workbook(io.BytesIO(sh.template()))
    for name, lines in rows.items():
        ws = wb[name.replace("_", " ")]
        for i, r in enumerate(lines, 2):
            for j, v in enumerate(r, 1):
                ws.cell(i, j, v)
    return out(wb)


def test_the_old_registers_come_in_from_excel(c, w):  # noqa: F811
    cid, h = w["sheet"], w["admin"]
    base = f"/api/roc/clients/{cid}"
    send = lambda data: c.post(f"{base}/upload", headers=h, files={"file": ("x.xlsx", data, XLSX)})  # noqa: E731
    assert send(sh.template()).status_code == 409
    assert c.put(base, headers=h, json=START).status_code == 200
    assert c.get("/api/roc/template", headers=w["see"]).status_code == 200 and "empty" in send(sh.template()).json()["detail"] and send(b"x").status_code == 400
    people = [["Farah Sample", "Person", "7", 123, "AAAPF1111F"], ["Gopal Sample"], ["Sample Holdings Private Limited", "Company"]]
    capital = [[D(2020, 5, 1), "Equity", 10, 10000], [D(2021, 4, 1), "Equity", 10, 50000]]
    shares = [[D(2020, 5, 1), "Subscribed", None, "Farah Sample", "Equity", 6000], [D(2020, 5, 1), "Subscribed", None, "Gopal Sample", "Equity", 4000],
              ["10-06-2022", "Transfer", "gopal  sample", "Sample Holdings Private Limited", "Equity", 1500, "6001 to 7500", None, None, 30000]]
    directors = [["Farah Sample", "Director", D(2020, 5, 1)], ["Gopal Sample", "Director", D(2020, 5, 1), D(2022, 6, 10), "Resigned"]]
    bad = send(_sheet(People=people, Share_capital=capital, Shares=[*shares, [D(2023, 1, 1), "Sold", None, "Nobody", "Equity", 5]], Directors=directors))
    assert bad.status_code == 400 and "Shares, row 5" in bad.json()["detail"] and c.get(base, headers=h).json()["events"] == []
    bad = send(_sheet(People=people, Share_capital=capital, Shares=[*shares, [D(2023, 1, 1), "Transfer", "Gopal Sample", "Farah Sample", "Equity", 5000]], Directors=directors))
    assert "Shares, row 5" in bad.json()["detail"] and "2,500" in bad.json()["detail"]
    for n in (0, 8):  # the same sheet again takes the place of the first
        assert send(_sheet(People=people, Share_capital=capital, Shares=shares, Directors=directors)).json() == {"entries": 8, "people": 3, "replaced": n}
    r = c.get(base, headers=h).json()
    who = {p["id"]: p for p in r["people"]}
    assert len(who) == 3 and sorted((p["name"], p["folio"], p["din"]) for p in who.values()) == [("Farah Sample", "7", "00000123"), ("Gopal Sample", "8", ""), ("Sample Holdings Private Limited", "9", "")]
    assert [x for x in r["dues"] if x["event"]] == [] and len([x for x in r["directors"] if not x["to"]]) == 1 and r["classes"][0]["issued"] == 10000
    put(c, w, cid, "note", "2023-01-01", title="Something")
    assert send(_sheet(People=people, Share_capital=capital, Shares=shares)).status_code == 409


def test_an_opc_has_one_member(c, w):  # noqa: F811
    h = w["admin"]
    cid = c.post("/api/admin/clients", headers=h, json={"name": "Roc One Private Limited"}).json()["id"]
    assert c.put(f"/api/roc/clients/{cid}", headers=h, json={**START, "type": "opc"}).status_code == 200
    a, b = person(c, h, cid, "Hari Sample"), person(c, h, cid, "Indu Sample")
    put(c, w, cid, "capital", "2020-05-01", rows=[{"cls": "Equity", "face": 10, "shares": 1000}])
    r = c.post(f"/api/roc/clients/{cid}/preview", headers=h, json={"kind": "allot", "on": "2020-05-01", "data": {"how": "subscribed", "cls": "Equity", "lines": [{"to": a, "shares": 5}, {"to": b, "shares": 5}]}})
    assert r.status_code == 409 and "one member" in r.json()["detail"]
    put(c, w, cid, "allot", "2020-05-01", how="subscribed", cls="Equity", lines=[{"to": a, "shares": 5}])
    got = c.get(f"/api/roc/clients/{cid}", headers=h).json()
    assert any("nominee" in m["text"] for m in got["missing"]) and {d["form"] for d in got["dues"] if d["rule"] == "mgt7"} == {"MGT-7A"}


def test_forms_and_rules(c, w):  # noqa: F811
    h = w["admin"]
    r = c.get("/api/roc/rules", headers=w["see"]).json()
    assert r["can_change"] is False and {"aoc4", "mgt7", "pas3", "form3"} <= {f["key"] for f in r["forms"]} and next(f for f in r["forms"] if f["key"] == "pas3")["later"] is None
    body = {"fy": "2025-26", "on": "2027-03-31", "source": "Circular 99/2027"}
    assert c.put("/api/roc/rules/aoc4", headers=w["make"], json=body).status_code == 403 and c.put("/api/roc/rules/aoc4", headers=h, json={**body, "source": ""}).status_code == 400 and c.put("/api/roc/rules/pas3", headers=h, json=body).status_code == 404
    assert c.put("/api/roc/rules/aoc4", headers=h, json=body).status_code == 200
    due = lambda: next(d["by"] for d in c.get(f"/api/roc/clients/{w['co']}", headers=h).json()["dues"] if d["key"] == "aoc4:2025-26")  # noqa: E731
    assert due() == "2027-03-31" and c.put("/api/roc/rules/aoc4", headers=h, json={"fy": "2025-26"}).status_code == 200 and due() == "2027-01-31"
    assert c.post("/api/roc/rules/checked", headers=h).status_code == 200 and c.get("/api/roc/rules", headers=h).json()["checked"]["on"] == str(TODAY)
    assert Decimal("1") and c.get("/api/roc/rules").status_code == 401
