"""Payroll > Registers: attendance day by day, and the forms of the Karnataka Shops Act."""

import io
import zipfile
from datetime import date
from types import SimpleNamespace as N

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from app.payroll import leave as lv
from app.payroll import registers as rg
from tests.test_payroll import level, upload
from tests.test_payroll_leave import _book, _took
from tests.test_tally import c, login  # noqa: F401  (c is the module's client fixture)

D = date
text = lambda data: " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(data)).pages).split())  # noqa: E731


# ---- the sums -----------------------------------------------------------------------------------------------------------
def test_codes_are_short_and_never_the_same():
    t = {i: N(name=n) for i, n in enumerate(("Casual and sick leave", "Casual sick leave", "Earned leave", "Leave without pay", "Leave pay", "H", "Ω"), 1)}
    got = rg.codes(t)
    assert got[1] == "CSL" and got[3] == "EL" and len(set(got.values())) == 7 and not set(got.values()) & set(rg.BASIC)


def test_grid_follows_leave_service_and_marks():
    b = _book(D(2026, 12, 1), **{"Casual leave": {"how": "yearly", "days": 24}, "Earned leave": {"how": "hand"}, "Maternity leave": {"how": "none", "all_days": True}})
    b.holidays = {D(2026, 12, 25)}
    e = N(id=1, joined=D(2026, 12, 2), left=D(2026, 12, 30))
    # 2 days of casual leave left: Friday and Monday paid, then half a day waived and the rest loss of pay, over a Sunday
    b.leaves[1] = [_took(1, D(2026, 12, 11), D(2026, 12, 15), days=4, waived=.5), _took(1, D(2026, 12, 21), days=.5)]
    got = rg.grid(b, [e], D(2026, 12, 1), {"1": {"3": "A", "13": "P", "14": "P", "25": "P", "4": "x"}})[1]
    day = lambda n: got["days"][n - 1]  # noqa: E731
    assert [day(n) for n in (1, 2, 3, 4, 6, 25, 26, 27, 31)] == ["-", "P", "A", "P", "WO", "P", "P", "WO", "-"]
    assert [day(n) for n in (11, 12, 13, 14, 15, 21)] == ["CL", "CL", "P", "LP", "LP/LW", "½LP"]
    assert got["fixed"][10] and got["fixed"][0] and not got["fixed"][12] and sum(rg.worked(x) for x in got["days"]) == 20 + .5
    b.leaves[1] = [_took(3, D(2026, 12, 5), D(2026, 12, 7), days=3)]
    assert rg.grid(b, [e], D(2026, 12, 1), {})[1]["days"][4:7] == ["ML"] * 3


def test_a_confirmed_month_is_undone_only_by_leave_or_service():
    a = {"1": ["P", "WO", "CL", "-"]}
    assert rg.same(a, {"1": ["A", "P", "EL", "-"]})
    assert not rg.same(a, {"1": ["P", "WO", "LP", "-"]}) and not rg.same(a, {"1": ["P", "WO", "P", "-"]}) and not rg.same(a, {"1": ["P", "WO", "CL", "P"]}) and not rg.same(a, {**a, "2": ["P"] * 4})


def test_leave_page_adds_up():
    b = _book(D(2026, 10, 1), **{"Earned leave": {"how": "worked", "per": 20, "carry": True}, "Casual leave": {"how": "yearly", "days": 12}})
    e = N(id=1, joined=D(2020, 1, 1), left=None)
    b.credits[1] = [N(type_id=1, day=D(2026, 10, 1), days=10, opening=True, note=""), N(type_id=1, day=D(2026, 11, 2), days=2, opening=False, note="")]
    b.leaves[1] = [_took(1, D(2026, 12, 28), D(2026, 12, 30), days=3), _took(2, D(2026, 12, 1))]
    got = rg.leave_page(b, e, D(2026, 12, 1), {D(2026, 12, 1): D(2027, 1, 2)}, lambda e, n, m: int(n) * 100)
    rows = got["earned"][0]["rows"]
    assert [r.get("what") for r in rows] == ["Balance on 01-10-2026", None, "Given", None, None, None]
    # October 27 and November 25 days worked; December 27 less 4 of leave
    assert [lv.num(r["worked"]) for r in rows if "worked" in r] == [27, 25, 23] and rows[4]["amount"] == 300 and rows[4]["paid_on"] == D(2027, 1, 2)
    assert lv.num(rows[-1]["credit"]) == lv.num(lv.walk(b, e, D(2026, 12, 1))[0][1]["left"]) == 10 + 2 + 75 / 20 - 3
    assert [(r["name"], r["year"], r["credit"], r["taken"], r["left"]) for r in got["other"]] == [("Casual leave", "2026", 3, 1, 2)]


# ---- through the app ------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def w(c):  # noqa: F811
    admin = login(c, "admin@sreshta.local")
    cid = c.post("/api/admin/clients", headers=admin, json={"name": "Registers Co"}).json()["id"]
    uid = c.post("/api/admin/users", headers=admin, json={"name": "Rekha", "email": "rekha@pay.test", "password": "Something-1234"}).json()["id"]
    assert c.put(f"/api/admin/users/{uid}/grants", headers=admin, json={"client_id": cid, "permissions": ["reco:view", "reco:prepare"]}).status_code == 200
    h = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": "rekha@pay.test", "password": "Something-1234"}).json()["token"]}
    return {"admin": admin, "cid": cid, "uid": uid, "h": h, "paul": h, "base": f"/api/payroll/clients/{cid}"}


def test_from_attendance_to_form_t(c, w):  # noqa: F811
    h, base = w["h"], w["base"]
    url, m = f"{base}/registers", "?month=2026-11"
    assert c.get(url + m, headers=h).status_code == 403 and c.get(f"{url}/days{m}", headers=h).status_code == 403 and c.get(f"{url}/form/t{m}", headers=h).status_code == 403
    level(c, w, "prepare")
    ids = {}
    for code, name, state in (("R1", "Meena", "Karnataka"), ("R2", "Kiran", "Karnataka"), ("R3", "Divya", "Telangana")):
        ids[code] = c.post(f"{base}/employees", headers=h, json={"code": code, "name": name, "gender": "F" if code != "R2" else "M", "designation": "Tailor", "dob": "1990-05-14", "state": state, "joined": "2024-01-01",
                                                                 "salary": {"starts": "2026-04-01", "parts": [{"kind": "basic", "name": "Basic", "amount": 26000}, {"kind": "other", "name": "Tea", "amount": 4000}]}}).json()["id"]
    see = c.get(url + m, headers=h).json()
    assert (see["people"], see["others"], see["attendance"], see["ready"]["T"], see["ready"]["Q"]) == (2, 1, "open", 0, 0) and see["missing"][0]["lacks"] == ["father's or husband's name", "address"]
    assert c.put(f"{url}/details", headers=h, json={"rows": [{"id": i, "father": f"Parent {k}", "address": "1 Sample Road"} for k, i in ids.items()]}).status_code == 200
    assert c.put(f"{url}/details", headers=h, json={"rows": [{"id": ids["R1"], "dob": "2025-01-01"}]}).status_code == 400 and c.put(f"{url}/details", headers=h, json={"rows": [{"id": ids["R1"], "gender": "F"}]}).status_code == 200
    see = c.get(url + m, headers=h).json()
    assert see["missing"] == [] and see["ready"] == {"T": 2, "F": 2, "H": 2, "Q": 2}
    one = c.get(f"/api/payroll/employees/{ids['R1']}", headers=h).json()
    assert one["father"] == "Parent R1" and one["designation"] == "Tailor"
    assert c.put(url, headers=h, json={"law": "shops", "hours": 8, "employer": "Sample Partner", "employer_address": "Bengaluru"}).status_code == 200
    # leave comes in, and can't be marked over
    assert c.post(f"{base}/leave/start", headers=h, json={"start": "2026-11", "weekly_off": [6]}).status_code == 200
    kinds = {t["name"]: t["id"] for t in c.get(f"{base}/leave{m}", headers=h).json()["types"]}
    took = {"employee_id": ids["R1"], "type_id": kinds["Casual and sick leave"], "start": "2026-11-16", "end": "2026-11-18"}
    lid = c.post(f"{base}/leave", headers=h, json=took).json()["ids"][0]
    days = lambda: {r["code"]: r for r in c.get(f"{url}/days{m}", headers=h).json()["rows"]}  # noqa: E731
    assert days()["R1"]["days"][14:19] == ["WO", "CSL", "CSL", "LP", "P"] and "R3" not in days() and days()["R1"]["unpaid"] == 1
    put = lambda confirm=False, **marks: c.put(f"{url}/days{m}", headers=h, json={"confirm": confirm, "rows": [{"id": ids["R1"], "marks": marks, "overtime": 2.5}]})  # noqa: E731
    assert put(**{"16": "P", "2": "A", "3": "P"}).status_code == 200 and days()["R1"]["days"][:3] == ["WO", "A", "P"] and days()["R1"]["days"][15] == "CSL"
    assert put(**{"32": "P"}).status_code == 400 and put(**{"4": "EL"}).status_code == 422
    # the sheet
    sheet = c.get(f"{url}/days.xlsx{m}", headers=h).content
    rows = list(load_workbook(io.BytesIO(sheet)).active.iter_rows(values_only=True))
    heads, r1, r2 = list(rows[0]), list(rows[1]), list(rows[2])
    bad = upload(c, w, f"{url}/days-upload{m}", heads, [[*r1[:17], "P", *r1[18:]], [*r2[:4], "zz", *r2[5:]], ["R3", "", "P"]]).json()["detail"]
    assert "day 16: on leave" in bad and "“ZZ”" in bad and "not found" in bad
    assert upload(c, w, f"{url}/days-upload{m}", heads, [r1, [*r2[:4], "hd", *r2[5:-1], 4]]).json() == {"employees": 2}
    assert days()["R2"]["days"][2] == "½A" and days()["R2"]["overtime"] == 4 and days()["R1"]["days"][1] == "A"
    # Form T needs the approved salary and the confirmed attendance
    form = lambda k, q=m: c.get(f"{url}/form/{k}{q}", headers=h)  # noqa: E731
    assert "Approve the salary" in form("t").json()["detail"]
    assert c.put(f"{url}/days?month=2027-01", headers=h, json={"confirm": True, "rows": []}).status_code in (409, 400) or date.today() >= D(2027, 1, 31)
    assert put(True).status_code == 200 and c.get(url + m, headers=h).json()["attendance"] == "confirmed"
    assert c.put(f"/api/payroll/leave/{lid}", headers=h, json={**took, "waived": 1, "reason": "Hospital"}).status_code == 200
    assert c.get(url + m, headers=h).json()["attendance"] == "changed"
    level(c, w, "full")
    net = c.get(f"{base}/months/2026-11", headers=h).json()["totals"]["net"]
    assert c.post(f"{base}/months/2026-11/approve", headers=h, json={"net": net}).status_code == 200
    assert "have changed since" in form("t").json()["detail"] and put(True).status_code == 200
    got = text(form("t").content)
    for x in ("FORM T", "November 2026", "Meena (R1)", "Parent R1", "Sample Partner", "CSL", "LW: Loss of pay waived", "Rekha"):
        assert x in got, x
    assert "Divya" not in got
    ws = load_workbook(io.BytesIO(form("t-sheet").content)).active
    head = [x.value for x in ws[4]]
    r = dict(zip(head, [x.value for x in ws[5]]))
    # 25 working days less 3 of leave and 1 absent
    assert (r["Name"], r["Days worked"], r["Hours"], r["Basic"], r["Total earned"]) == ("Meena", 21, 21 * 8 + 2.5, 26000, 30000) and r["Total earned"] - r["Total cut"] == r["Net pay"]
    earn = head.index("Basic")
    assert sum(ws.cell(5, earn + 1 + i).value for i in range(11)) == 30000 and sum(ws.cell(5, earn + 13 + i).value for i in range(10)) == r["Total cut"]
    # a holiday or weekly off changed later doesn't undo the month
    assert c.put(f"{base}/leave/holidays", headers=h, json={"holidays": [{"on": "2026-11-26", "name": "Later"}]}).status_code == 200 and form("t").status_code == 200
    # the other forms
    f = text(form("f").content)
    assert "FORM F" in f and "Parent R2" in f and "Part II" in f and "Divya" not in f
    assert "belongs to the employee" in text(form("h").content) and "1 Sample Road" in text(form("h").content)
    q = text(c.get(f"{url}/form/q{m}&employee={ids['R1']}", headers=h).content)
    assert "Appointment order" in q and "14-05-1990" in q and "Sunday" in q and "Kiran" not in q
    assert "Sunday" in text(form("p").content) and "VISIT BOOK" in text(form("visit").content) and form("x").status_code == 404
    with zipfile.ZipFile(io.BytesIO(form("month").content)) as z:
        assert len(z.namelist()) == 4


def test_the_annual_return(c, w):  # noqa: F811
    h, url = w["h"], f"{w['base']}/registers"
    r = c.get(f"{url}/return?year=2026", headers=h).json()
    v = r["values"]
    assert (v["start"], v["end"], v["men"], v["women"], v["women_days"], v["men_days"], v["wages"]) == (2, 2, 1, 1, 21, 24.5, 60000) and v["el_women_days"] == 0 and v["sl_women_days"] == 2 and v["sl_women_took"] == 1
    assert "2026-10" in r["no_days"] and "2026-11" not in r["no_days"] + r["no_pay"] and r["early"] and r["due"] == "2027-01-31"
    put = lambda **t: c.put(f"{url}/return?year=2026", headers=h, json={"typed": t})  # noqa: E731
    assert put(fines="x").status_code == 400 and put(canteen="maybe").status_code == 400
    assert put(nature="Tailoring & sale", canteen="no", resigned=0, before_women_days=70, before_wages=100000, zzz="1").status_code == 200
    r = c.get(f"{url}/return?year=2026", headers=h).json()
    assert r["values"]["women_days"] == 91 and r["values"]["wages"] == 160000 and r["typed"] == {"nature": "Tailoring & sale", "canteen": "no", "resigned": 0, "before_women_days": 70, "before_wages": 100000}
    got = text(c.get(f"{url}/return.pdf?year=2026", headers=h).content)
    assert "FORM U" in got and "Tailoring & sale" in got and "1,60,000" in got
    assert c.get(f"{url}/return?year=2020", headers=h).status_code == 400


def test_display_files_and_the_law(c, w):  # noqa: F811
    h, url, m = w["h"], f"{w['base']}/registers", "?month=2026-11"
    send = lambda name, data: c.post(f"{url}/files/certificate", headers=h, files={"file": (name, data)})  # noqa: E731
    assert send("a.txt", b"hello").status_code == 400 and send("Form C.pdf", b"%PDF-1.4 one").status_code == 200 and send("Form C 2.pdf", b"%PDF-1.4 two").status_code == 200
    assert c.get(f"{url}/files/certificate", headers=h).content == b"%PDF-1.4 two" and c.get(f"{url}/files/extracts", headers=h).status_code == 404
    assert c.put(f"{url}/board", headers=h, json={"checked": True}).status_code == 200
    see = c.get(url + m, headers=h).json()
    assert see["files"] == {"certificate": "Form C 2.pdf"} and see["board"]["by"] == "Rekha" and see["employer"] == "Sample Partner"
    assert c.delete(f"{url}/files/certificate", headers=h).status_code == 200 and c.get(url + m, headers=h).json()["files"] == {}
    assert "registers" not in c.get(f"{w['base']}/settings", headers=h).json()
    assert c.put(url, headers=h, json={"law": "codes"}).status_code == 200 and c.get(f"{url}/form/t{m}", headers=h).status_code == 409 and c.get(f"{url}/return?year=2026", headers=h).status_code == 409
    other = login(c, "staff@sreshta.local")
    assert c.get(url + m, headers=other).status_code == 403 and c.get(f"{url}/files/certificate", headers=other).status_code == 403
