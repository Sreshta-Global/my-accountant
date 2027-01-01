"""Payroll > Leave: balances, loss of pay and waiving it, and what goes into the salary."""

import io
from datetime import date
from decimal import Decimal
from fractions import Fraction as F
from types import SimpleNamespace as N

import pytest
from openpyxl import load_workbook

from app.models import PayLeave
from app.payroll import leave as lv
from tests.test_payroll import level, upload
from tests.test_tally import c, login  # noqa: F401  (c is the module's client fixture)

D = date


def _book(start=D(2026, 4, 1), year_start=1, **types):
    kinds = {i: N(id=i, name=n, off=False, data=d) for i, (n, d) in enumerate(types.items(), 1)}
    return lv.Book(start, year_start, {6}, False, set(), kinds)


def _took(tid, a, b=None, days=1, **kw):
    return PayLeave(type_id=tid, start=a, end=b or a, days=Decimal(str(days)), waived=Decimal(str(kw.pop("waived", 0))), **kw)


E = N(id=1, joined=D(2020, 1, 1), left=None)


def left(b, e, until, *leaves, t=1):
    return lv.num(lv.half(lv.walk(b, e, until, list(leaves))[0][t]["left"]))


# ---- the sums -----------------------------------------------------------------------------------------------------------
def test_yearly_days_and_the_year_end():
    b = _book(D(2027, 1, 1), cl={"how": "yearly", "days": 12})
    assert left(b, E, D(2027, 1, 1)) == 12
    assert left(_book(D(2026, 12, 1), cl={"how": "yearly", "days": 12}), E, D(2026, 12, 1)) == 1  # started in the last month of the year
    joiner = N(id=2, joined=D(2027, 7, 20), left=None)
    assert left(b, joiner, D(2027, 7, 1)) == 6 and left(_book(D(2027, 1, 1), cl={"how": "yearly", "days": 12, "part_year": False}), joiner, D(2027, 7, 1)) == 12
    assert left(b, E, D(2028, 1, 1), _took(1, D(2027, 5, 3), days=3)) == 12  # the rest of 2027 ends
    keep = _book(D(2027, 1, 1), cl={"how": "yearly", "days": 12, "carry": True, "carry_max": 5})
    assert left(keep, E, D(2028, 1, 1), _took(1, D(2027, 5, 3), days=3)) == 17
    assert left(_book(D(2027, 1, 1), 4, cl={"how": "yearly", "days": 12}), E, D(2027, 4, 1)) == 12  # a year from April


def test_monthly_and_earned_by_work():
    b = _book(D(2027, 1, 1), m={"how": "monthly", "days": 18}, el={"how": "worked", "per": 20, "carry": True, "carry_max": 45})
    assert left(b, E, D(2027, 2, 1)) == 3
    # January 2027 has 31 days and 5 Sundays: 26 worked, 1.3 earned, of which 1 can be used
    assert left(b, E, D(2027, 1, 1), t=2) == 1
    assert lv.walk(b, E, D(2027, 1, 1), [_took(1, D(2027, 1, 4), D(2027, 1, 9), 6)])[0][2]["left"] == F(20, 20)
    b.typed[(1, D(2027, 1, 1))] = F(6)
    assert lv.walk(b, E, D(2027, 1, 1), [])[0][2]["left"] == 1


def test_excess_is_loss_of_pay_unless_waived_or_taken_elsewhere():
    b = _book(D(2027, 1, 1), cl={"how": "yearly", "days": 2}, el={"how": "yearly", "days": 1}, none={"how": "none", "paid": False}, mat={"how": "none"})
    met = lambda x: {k: lv.num(v) for k, v in lv.walk(b, E, D(2027, 1, 1), [x])[1][x].items() if k != "before"}  # noqa: E731
    jan = D(2027, 1, 4), D(2027, 1, 8)
    assert met(_took(1, *jan, 5)) == {"paid": 2, "also": 0, "over": 3, "waived": 0, "lop": 3}
    assert met(_took(1, *jan, 5, waived=1.5)) == {"paid": 2, "also": 0, "over": 3, "waived": 1.5, "lop": 1.5}
    assert met(_took(1, *jan, 5, also_id=2, waived=9)) == {"paid": 2, "also": 1, "over": 2, "waived": 2, "lop": 0}
    assert met(_took(3, *jan, 5))["lop"] == 5 and met(_took(4, *jan, 5))["paid"] == 5
    # in the order taken, and a leave can't be used before its months of work
    a, z = _took(1, D(2027, 1, 20), days=2), _took(1, D(2027, 1, 5), days=1)
    got = lv.walk(b, E, D(2027, 1, 1), [a, z])[1]
    assert (got[z]["lop"], got[a]["lop"]) == (0, 1)
    new, late = N(id=2, joined=D(2027, 1, 10), left=None), _book(D(2027, 1, 1), cl={"how": "yearly", "days": 12, "after": 3, "part_year": False})
    x, y = _took(1, D(2027, 4, 9)), _took(1, D(2027, 4, 10))
    got = lv.walk(late, new, D(2027, 4, 1), [x, y])[1]
    assert (got[x]["lop"], got[y]["lop"]) == (1, 0)


# ---- through the app ------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def w(c):  # noqa: F811
    admin = login(c, "admin@sreshta.local")
    cid = c.post("/api/admin/clients", headers=admin, json={"name": "Leave Co"}).json()["id"]
    uid = c.post("/api/admin/users", headers=admin, json={"name": "Leela", "email": "leela@pay.test", "password": "Something-1234"}).json()["id"]
    assert c.put(f"/api/admin/users/{uid}/grants", headers=admin, json={"client_id": cid, "permissions": ["reco:view", "reco:prepare"]}).status_code == 200
    h = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": "leela@pay.test", "password": "Something-1234"}).json()["token"]}
    return {"admin": admin, "cid": cid, "uid": uid, "h": h, "base": f"/api/payroll/clients/{cid}"}


def test_leave_from_start_to_salary(c, w):  # noqa: F811
    h, base = w["h"], w["base"]
    url = f"{base}/leave"
    assert c.get(f"{url}?month=2026-11", headers=h).status_code == 403
    level(c, w, "prepare")
    ids = {}
    for code, name, sex in (("L1", "Meena", "F"), ("L2", "Kiran", "M")):
        ids[code] = c.post(f"{base}/employees", headers=h, json={"code": code, "name": name, "gender": sex, "state": "Karnataka", "joined": "2024-01-01", "salary": {"starts": "2026-04-01", "parts": [{"kind": "basic", "name": "Basic", "amount": 30000}]}}).json()["id"]
    pay = lambda m="2026-11": {r["person"]["code"]: r for r in c.get(f"{base}/months/{m}", headers=h).json()["rows"]}  # noqa: E731
    assert "leave" not in pay()["L1"] and not c.get(f"{url}?month=2026-11", headers=h).json()["started"]
    entry = {"employee_id": ids["L1"], "type_id": 0, "start": "2026-11-16", "end": "2026-11-20"}
    assert c.post(url, headers=h, json=entry).status_code == 409
    assert c.post(f"{url}/start", headers=h, json={"start": "2026-11", "weekly_off": [6]}).status_code == 200
    assert c.post(f"{url}/start", headers=h, json={"start": "2026-11"}).status_code == 409
    see = lambda m="2026-11": c.get(f"{url}?month={m}", headers=h).json()  # noqa: E731
    t = {x["name"]: x["id"] for x in see()["types"]}
    cl, el, mat, comp = t["Casual and sick leave"], t["Earned leave"], t["Maternity leave"], t["Compensatory off"]
    assert c.put(f"{url}/holidays", headers=h, json={"holidays": [{"on": "2026-11-18", "name": "Sample day"}]}).status_code == 200
    # started in November, so 2 of the 12 days: Monday to Friday without the holiday is 4 days, 2 of them over
    entry["type_id"] = cl
    got = c.post(f"{url}/try", headers=h, json=entry).json()
    one = got["entries"][0]
    assert (one["days"], one["left_before"], one["paid"], one["lop"], one["cut"]) == (4, 2, 2, 2, 2000) and see()["entries"] == []
    assert c.put(f"{url}/opening", headers=h, json={"rows": [{"employee_id": ids["L1"], "type_id": cl, "days": 1}, {"employee_id": ids["L1"], "type_id": el, "days": 1}]}).status_code == 200
    got = c.post(f"{url}/try", headers=h, json=entry).json()
    assert got["entries"][0]["lop"] == 3 and got["others"] == [{"id": el, "name": "Earned leave", "left": 1}]
    lid = c.post(url, headers=h, json=entry).json()["ids"][0]
    r = pay()["L1"]
    assert (r["leave"]["lop"], r["off"], r["gross"], r["given"]) == (3, 3, 27000, {})
    # waived in part, with a reason; the rest from earned leave
    assert c.put(f"/api/payroll/leave/{lid}", headers=h, json={**entry, "waived": 1}).status_code == 400
    assert c.put(f"/api/payroll/leave/{lid}", headers=h, json={**entry, "waived": 4, "reason": "x"}).status_code == 400
    assert c.put(f"/api/payroll/leave/{lid}", headers=h, json={**entry, "also_id": el, "waived": 1, "reason": "Hospital"}).status_code == 200
    x = see()["entries"][0]
    assert (x["paid"], x["paid_also"], x["waived"], x["lop"], x["waived_by"]) == (1, 1, 1, 1, "Leela")
    r = pay()["L1"]
    assert r["gross"] == 29000 and "Loss of pay waived for 1 day, by Leela: Hospital" in [p["text"] for p in r["points"]]
    # what can't be entered
    bad = lambda **kw: c.post(url, headers=h, json={**entry, **kw}).json()["detail"]  # noqa: E731
    assert "already has" in bad() and "only for women" in bad(employee_id=ids["L2"], type_id=mat) and "is kept here from" in bad(start="2026-10-01", end="2026-10-01")
    assert "Only weekly offs" in bad(start="2026-11-22", end="2026-11-22") and "whole and half" in bad(start="2026-11-24", end="2026-11-24", days=0.3) and "fewer days" in bad(start="2026-11-24", end="2026-11-24", days=2)
    half = {**entry, "start": "2026-11-25", "end": "2026-11-25", "days": 0.5}
    assert c.post(url, headers=h, json=half).status_code == 200 and c.post(url, headers=h, json=half).status_code == 200 and "two half days" in c.post(url, headers=h, json=half).json()["detail"]
    # over a month end: an entry for each month
    r = c.post(url, headers=h, json={**entry, "employee_id": ids["L2"], "start": "2026-11-30", "end": "2026-12-02"}).json()
    assert r["months"] == ["2026-11", "2026-12"] and [(x["month"], x["days"], x["paid"]) for x in see()["later"]] == [("2026-12", 2, 1)]
    assert c.delete(f"/api/payroll/leave/{r['ids'][1]}", headers=h).status_code == 200
    # a day given by hand, and the sheet
    assert c.post(f"{url}/credits", headers=h, json={"employee_id": ids["L2"], "type_id": comp, "day": "2026-11-08", "days": 1, "note": "Worked on Sunday"}).status_code == 200
    assert c.post(f"{url}/credits", headers=h, json={"employee_id": ids["L2"], "type_id": mat, "day": "2026-11-08", "days": 1}).status_code == 400
    heads = [x.value for x in load_workbook(io.BytesIO(c.get(f"{url}/template.xlsx", headers=h).content)).active[1]]
    send = lambda *rows: upload(c, w | {"paul": h}, f"{url}/upload", heads, rows)  # noqa: E731
    r = send(["L2", "", "Compensatory off", "10-11-2026", None, None, None], ["L9", "", "x", None, None, None, None], ["L1", "", "Compensatory off", "16-11-2026", None, None, None])
    assert r.status_code == 400 and "Row 3: employee number not found" in r.json()["detail"] and "Row 4: Meena already has" in r.json()["detail"]
    assert send(["L2", "", "compensatory off", "10-11-2026", None, None, "Rest"]).json() == {"added": 1}
    bal = {r["code"]: r for r in c.get(f"{url}/balances?month=2026-11", headers=h).json()["rows"]}
    assert bal["L2"]["of"][str(comp)] == {"given": 1, "taken": 1, "left": 0} and bal["L2"]["of"][str(cl)] == {"given": 2, "taken": 1, "left": 1}
    assert bal["L1"]["opening"] == {str(cl): 1, str(el): 1}
    # typed days count besides, and the sheet of Attendance says so
    assert c.put(f"{base}/months/2026-11", headers=h, json={"rows": [{"employee_id": ids["L1"], "off": 1}]}).status_code == 200
    r = pay()["L1"]
    assert r["off"] == 3 and any("cut twice" in p["text"] for p in r["points"])
    ws = load_workbook(io.BytesIO(c.get(f"{base}/months/2026-11/template.xlsx", headers=h).content)).active
    assert ws["C1"].value == "Other unpaid days, not in Leave"
    assert upload(c, w | {"paul": h}, f"{base}/months/2026-11/upload", ["Employee number", ws["C1"].value], [["L1", 0]]).status_code == 200 and pay()["L1"]["off"] == 2

    # approved: locked, and later changes of the balance leave it alone
    level(c, w, "full")
    net = c.get(f"{base}/months/2026-11", headers=h).json()["totals"]["net"]
    mid = c.post(f"{base}/months/2026-11/approve", headers=h, json={"net": net}).json()["id"]
    assert c.put(f"/api/payroll/leave/{lid}", headers=h, json=entry).status_code == 409 and c.delete(f"/api/payroll/leave/{lid}", headers=h).status_code == 409 and c.post(url, headers=h, json={**entry, "start": "2026-11-27", "end": "2026-11-27"}).status_code == 409
    assert c.put(f"{url}/opening", headers=h, json={"rows": [{"employee_id": ids["L1"], "type_id": cl, "days": 10}]}).status_code == 200
    mine = lambda: next(x for x in see()["entries"] if x["id"] == lid)  # noqa: E731
    x = mine()
    assert x["locked"] and (x["paid"], x["lop"]) == (1, 1) and pay()["L1"]["gross"] == r["gross"] + 1000
    assert c.get(f"/api/payroll/months/{mid}/file/payslips", headers=h).content[:4] == b"%PDF"
    assert c.post(f"/api/payroll/months/{mid}/reopen", headers=w["admin"]).status_code == 200
    assert mine()["paid"] == 4


def test_types_copy_and_the_log(c, w):  # noqa: F811
    h, admin, url = w["h"], w["admin"], f"{w['base']}/leave"
    new = {"name": "Marriage leave", "how": "yearly", "days": 5}
    assert c.post(f"{url}/types", headers=h, json={**new, "days": 0}).status_code == 400
    tid = c.post(f"{url}/types", headers=h, json=new).json()["id"]
    assert c.post(f"{url}/types", headers=h, json={**new, "name": "marriage  LEAVE"}).status_code == 409
    assert c.put(f"/api/payroll/leave-types/{tid}", headers=h, json={**new, "days": 7}).status_code == 200
    types = {t["name"]: t for t in c.get(f"{url}?month=2026-11", headers=h).json()["types"]}
    assert types["Marriage leave"]["days"] == 7 and c.delete(f"/api/payroll/leave-types/{types['Casual and sick leave']['id']}", headers=h).status_code == 409
    other = c.post("/api/admin/clients", headers=admin, json={"name": "Leave Two"}).json()["id"]
    there = f"/api/payroll/clients/{other}/leave"
    assert c.post(f"{there}/start", headers=h, json={"start": "2026-12", "copy_from": w["cid"]}).status_code == 403
    assert c.post(f"{there}/start", headers=admin, json={"start": "2026-12", "copy_from": w["cid"]}).status_code == 200
    s = c.get(f"{there}?month=2026-12", headers=admin).json()
    assert [t["name"] for t in s["types"]] == list(types) and s["setup"]["holidays"] == [{"on": "2026-11-18", "name": "Sample day"}]
    assert c.get(f"{url}?month=2026-11", headers=h).json()["others"] == []  # Leela has no Payroll there
    assert c.delete(f"/api/payroll/leave-types/{tid}", headers=h).status_code == 200
    assert c.post(f"{url}/copy", headers=admin, json={"client_id": other}).json() == {"types": 1, "holidays": 0}
    assert "Hospital" not in c.get("/api/audit-log?limit=200", headers=admin).text
    # the company's other payroll settings are not touched, and don't show the leave set-up
    assert "leave" not in c.get(f"{w['base']}/settings", headers=h).json()
