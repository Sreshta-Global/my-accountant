"""Payroll: the sums, who may see them, the month from typing to approval, the files, and the entry for the books."""

import io
import json
from datetime import date
from decimal import Decimal

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import text

from app.core.db import session_factory, set_tenant
from app.models import AuditEvent, LedgerAccount, Org, PayEmployee
from app.payroll import engine as g
from app.payroll import payslip, sheets
from app.payroll import rules as R
from tests.test_tally import COMPANIES, GROUPS, c, login  # noqa: F401  (c is the module's client fixture)
from tests.test_tally_post import CREATED_PRIME, _answer, _next

RULES = R.merged([])
CO = {"pf_on": True, "esi_on": True, "lwf_on": True, "day_basis": "calendar"}
STAFF = {"code": "E1", "name": "Asha", "state": "Karnataka", "joined": date(2020, 1, 1), "left": None, "dob": None, "uan": "1", "esi_no": "1", "account": "1", "ifsc": "1"}


def sal(frm=date(2020, 1, 1), **parts):
    return {"from": frm, "parts": [{"kind": k, "name": g.PART_KINDS[k][0], "amount": v} for k, v in parts.items()]}


def pay(month, *salaries, given=None, heads=None, rules=RULES, company=CO, esi_before=False, incomes=None, **kw):
    return g.pay({**STAFF, "salaries": list(salaries), **kw}, given or {}, month, company=company, rules=rules, heads=heads or {}, esi_before=esi_before, incomes=incomes)


# ---- the sums -----------------------------------------------------------------------------------------------------------
def test_pf_limit_changes_inside_september_2026():
    m = lambda n: date(2026, n, 1)  # noqa: E731
    assert [pay(m(n), sal(basic=40000))["pf_wages"] for n in (8, 9, 10)] == [15000, 19667, 25000]
    assert pay(m(9), sal(basic=20000))["pf_wages"] == 17333  # EPFO's own example
    r = pay(m(10), sal(basic=40000))
    assert (r["pf"], r["pension"], r["pf_co"]) == (3000, 2083, 917)
    r = pay(m(10), sal(basic=40000), pf_on_full=True)  # on full wages: the pension part stays at the limit
    assert (r["pf_wages"], r["pf"], r["pension"], r["pf_co"]) == (40000, 4800, 2083, 2717)
    r = pay(m(10), sal(basic=40000), pension=False)
    assert (r["pension"], r["pf_co"], r["pension_wages"]) == (0, 3000, 0)


def test_allowances_over_half_are_added_back():
    r = pay(date(2026, 10, 1), sal(basic=8000, hra=6000, conveyance=6000))
    assert (r["left_out"], r["added_back"], r["wages"]) == (12000, 2000, 10000)
    assert pay(date(2026, 10, 1), sal(basic=12000, hra=8000))["wages"] == 12000


def test_esi_cover_and_rounding():
    m = date(2026, 11, 1)
    r = pay(m, sal(basic=20001))
    assert (r["esi"], r["esi_co"]) == (151, 651)  # 150.0075 and 650.03, both to the next rupee
    assert not pay(m, sal(basic=21001))["esi_covered"] and pay(m, sal(basic=21001), disability=True)["esi_covered"]
    r = pay(m, sal(basic=30000), esi_before=True)  # a rise in the middle of the period keeps the cover, on the whole wage
    assert r["esi"] == 225 and any("contribution period" in p["text"] for p in r["points"])
    r = pay(m, sal(basic=5000))
    assert r["esi"] == 0 and r["esi_co"] == 163  # under 176 a day: only the company pays
    assert g.esi_period(date(2027, 2, 1))[0] == date(2026, 10, 1) and g.esi_period(date(2026, 9, 1))[0] == date(2026, 4, 1)


def test_professional_tax_by_state():
    pt = lambda month, amount, **kw: pay(month, sal(basic=amount), **kw)["pt"]  # noqa: E731
    dec, feb = date(2026, 12, 1), date(2027, 2, 1)
    assert [pt(dec, 24999), pt(dec, 25000), pt(feb, 25000), pt(dec, 90000, pt_exempt=True)] == [0, 200, 300, 0]
    assert [pt(dec, 9000, state="Maharashtra"), pt(dec, 20000, state="Maharashtra", gender="F"), pt(feb, 20000, state="Maharashtra")] == [175, 0, 300]
    assert pt(dec, 90000, state="Delhi") == 0
    year = {k: 30000 for k in g.fin_year(dec)}  # 3,60,000 a year: 2,000 in Madhya Pradesh, the rest in March
    mp = [pay(k, sal(basic=30000), state="Madhya Pradesh", incomes=year)["pt"] for k in g.fin_year(dec)]
    assert mp == [166] * 11 + [174]
    tn = [pay(k, sal(basic=10000), state="Tamil Nadu", incomes={k: 10000 for k in g.fin_year(dec)})["pt"] for k in g.fin_year(dec)]
    assert tn == [0, 0, 0, 0, 930, 0, 0, 0, 0, 930, 0, 0]
    r = pay(dec, sal(basic=30000), state="Kerala")
    assert [p for p in r["points"] if p["stop"]] == [{"stop": True, "text": "No professional tax rule for Kerala. Add it under Rules by state"}]
    off = pay(dec, sal(basic=30000), state="Kerala", company={**CO, "pt_on": False})  # not for this company: no tax and no rule needed
    assert off["pt"] == 0 and not [p for p in off["points"] if p["stop"]]
    assert pay(dec, sal(basic=30000), company={**CO, "pt_on": False})["pt"] == 0


def test_welfare_fund_only_in_december_and_from_ten_people():
    d, n = date(2026, 12, 1), date(2026, 11, 1)
    got = lambda m, heads, **kw: (lambda r: (r["lwf"], r["lwf_co"]))(pay(m, sal(basic=30000), heads={"Karnataka": heads}, **kw))  # noqa: E731
    assert [got(d, 10), got(d, 9), got(n, 10), got(d, 10, left=date(2026, 12, 20))] == [(50, 100), (0, 0), (0, 0), (0, 0)]


def test_part_months_and_new_salary():
    dec = date(2026, 12, 1)
    assert pay(dec, sal(basic=31000), given={"off": 1})["gross"] == 30000
    assert pay(dec, sal(basic=31000), joined=date(2026, 12, 17))["gross"] == 15000
    assert pay(dec, sal(basic=26000), given={"off": 1}, company={**CO, "day_basis": "26"})["gross"] == 25000
    r = pay(dec, sal(basic=31000), sal(date(2026, 12, 11), basic=62000))
    assert r["gross"] == 10000 + 42000 and len(r["earnings"]) == 1
    assert pay(dec, sal(basic=31000), given={"off": 31})["net"] == 0
    r = pay(dec, sal(basic=31000), given={"off": 32})
    assert any(p["stop"] for p in r["points"])
    assert any(p["stop"] for p in pay(dec, sal(date(2026, 12, 5), basic=1000))["points"])
    r = pay(dec, sal(basic=10000), given={"loan": 9000.4, "overtime": 100.5, "arrears": 50})
    assert r["loan"] == 9000 and [x["amount"] for x in r["earnings"]] == [10000, 101, 50]
    assert any(p["stop"] and "more than the pay" in p["text"] for p in pay(dec, sal(basic=10000), given={"loan": 9900})["points"])


def test_totals_add_up_and_small_company_pays_the_least_charge():
    rows = [pay(date(2026, 11, 1), sal(basic=20000, hra=5000)), pay(date(2026, 11, 1), sal(basic=30000))]
    t = g.totals(rows)
    assert t["charges"] == 500 and t["insurance"] == 225 and t["pf_all"] == 2 * t["pf"] + 725
    assert t["gross"] - t["deductions"] == t["net"] == sum(r["net"] for r in rows)
    from app.payroll import entry

    a = entry.amounts(t)
    side = lambda s: sum(v for r, v in a.items() if entry.ROLES[r][1] == s)  # noqa: E731
    assert side("Dr") == side("Cr") > 0
    assert g.totals([pay(date(2026, 11, 1), sal(basic=20000), pf=False)])["charges"] == 0


def test_amount_in_words():
    assert payslip.words(134183) == "one lakh thirty four thousand one hundred eighty three"


# ---- the screens' calls --------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def w(c):  # noqa: F811
    admin = login(c, "admin@sreshta.local")
    cid = c.post("/api/admin/clients", headers=admin, json={"name": "Pay Co", "gstin": "29AABCP7777A1Z5"}).json()["id"]
    oid = c.post(f"/api/admin/clients/{cid}/orgs", headers=admin, json={"name": "Pay Co", "provider": "tally"}).json()["id"]
    uid = c.post("/api/admin/users", headers=admin, json={"name": "Paul", "email": "paul@pay.test", "password": "Something-1234"}).json()["id"]
    full = [f"{m}:{a}" for m in ("reco", "bills", "banking") for a in ("view", "prepare", "approve", "post")]
    assert c.put(f"/api/admin/users/{uid}/grants", headers=admin, json={"client_id": cid, "permissions": full}).status_code == 200
    paul = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": "paul@pay.test", "password": "Something-1234"}).json()["token"]}
    return {"admin": admin, "cid": cid, "oid": oid, "uid": uid, "paul": paul, "full": full}


def level(c, w, lv, code=200):  # noqa: F811
    r = c.put(f"/api/payroll/access/{w['uid']}", headers=w["admin"], json={"client_ids": [w["cid"]], "level": lv})
    assert r.status_code == code, r.text


def test_salary_needs_its_own_permission(c, w):  # noqa: F811
    url = f"/api/payroll/clients/{w['cid']}/employees"
    assert c.get(url, headers=w["paul"]).status_code == 403  # every other permission of the company, and still no salary
    assert c.get("/api/payroll/companies?month=2026-11", headers=w["paul"]).json() == {"companies": [], "not_started": []}
    assert c.get("/api/payroll/rules", headers=w["paul"]).status_code == 403
    level(c, w, "prepare")
    assert c.get(url, headers=w["paul"]).status_code == 200
    # an ordinary change of access keeps payroll, closing the company takes it away, and the ordinary screen can't give it
    grants = lambda p: c.put(f"/api/admin/users/{w['uid']}/grants", headers=w["admin"], json={"client_id": w["cid"], "permissions": p}).status_code  # noqa: E731
    assert grants(w["full"][:2]) == 200 and c.get(url, headers=w["paul"]).status_code == 200
    assert grants(["payroll:view"]) >= 400
    assert grants([]) == 200 and c.get(url, headers=w["paul"]).status_code == 403
    level(c, w, "full", 409)  # not without the company itself
    assert grants(w["full"]) == 200
    assert c.put(f"/api/payroll/access/{w['uid']}", headers=w["paul"], json={"client_ids": [w["cid"]], "level": "full"}).status_code == 403


def test_trackers_list_does_not_give_or_count_payroll(c, w):  # noqa: F811
    from app import user_access

    assert not {m for m, _ in user_access.permissions("full")} & {"payroll", "admin"}


def upload(c, w, url, heads, rows, who="paul"):  # noqa: F811
    wb = Workbook()
    wb.active.append(heads)
    for r in rows:
        wb.active.append(r)
    return c.post(url, headers=w[who], files={"file": ("x.xlsx", sheets.out(wb), sheets.XLSX)})


HEADS = ["Employee number", "Name", "State of work", "Joined on", "PAN", "UAN", "ESI number", "Bank account", "IFSC", "Basic", "House rent allowance", "In PF (Yes/No)"]


def test_employees(c, w):  # noqa: F811
    level(c, w, "prepare")
    base, h = f"/api/payroll/clients/{w['cid']}", w["paul"]
    assert c.get("/api/payroll/employees-template.xlsx", headers=h).status_code == 200
    up = lambda *rows, heads=HEADS: upload(c, w, f"{base}/employees-upload", heads, rows)  # noqa: E731
    ok = ["E1", "Asha Rao", "karnataka", "01-04-2024", "ABCDE1234F", "100000000001", None, "123456789012", "HDFC0001234", 60000, 30000, "Yes"]
    r = up(ok, ["E2", "Ravi", "Karnatka", "2024", "BAD", None, None, None, None, "x", None, "maybe"])
    assert r.status_code == 400
    for part in ("Nothing was saved", "not a state", "not a date", "PAN is 5 letters", "not a number", "type Yes or No"):
        assert part in r.json()["detail"], r.json()
    assert c.get(f"{base}/employees", headers=h).json() == []
    r = up(ok, ["E2", "Ravi", None, date(2025, 1, 1), None, 100000000002, "1234567890", None, None, 18000, 2000, None])
    assert r.json() == {"added": 2, "changed": 0}, r.text
    assert upload(c, w, f"{base}/employees-upload", ["Name"], [["x"]]).status_code == 400
    assert c.post(f"{base}/employees-upload", headers=h, files={"file": ("x.xlsx", b"nonsense", sheets.XLSX)}).status_code == 400
    # the second upload changes only what is typed, and a salary needs its date
    assert "Salary from is needed" in up(["E1", "Asha Rao", 70000], heads=["Employee number", "Name", "Basic"]).json()["detail"]
    assert up(["E1", "Asha R", 70000, "01-12-2026"], heads=["Employee number", "Name", "Basic", "Salary from"]).json() == {"added": 0, "changed": 1}
    asha, ravi = c.get(f"{base}/employees", headers=h).json()
    one = c.get(f"/api/payroll/employees/{asha['id']}", headers=h).json()
    assert one["name"] == "Asha R" and one["pan"] == "ABCDE1234F" and [s["from"] for s in one["salaries"]] == ["2024-04-01", "2026-12-01"]
    assert ravi["state"] == "Karnataka" and ravi["lacks"] == ["PAN", "bank account"]
    # one by one
    new = {"code": "E3", "name": "Meena", "state": "Karnataka", "joined": "2026-11-16", "gender": "F", "dob": "1990-01-01",
           "salary": {"starts": "2026-11-16", "parts": [{"kind": "basic", "name": "Basic", "amount": 30000}]}}
    assert c.post(f"{base}/employees", headers=h, json={**new, "ifsc": "x"}).status_code == 400
    eid = c.post(f"{base}/employees", headers=h, json=new).json()["id"]
    assert c.post(f"{base}/employees", headers=h, json=new).status_code == 409
    assert c.put(f"/api/payroll/employees/{eid}", headers=h, json={**new, "uan": "100000000003"}).status_code == 200
    assert c.put(f"/api/payroll/employees/{eid}", headers=h, json={**new, "code": "e1", "uan": "1"}).status_code == 400
    part = lambda k, a: {"kind": k, "name": g.PART_KINDS[k][0], "amount": a}  # noqa: E731
    assert c.put(f"/api/payroll/employees/{eid}/salary", headers=h, json={"starts": "2026-11-16", "parts": [part("basic", 20000), part("hra", 12000)]}).status_code == 200
    t = c.post(f"{base}/try", headers=h, json={"state": "Karnataka", "parts": [part("basic", 40000), part("hra", 20000)]}).json()
    assert (t["gross"], t["wages"], t["pf"], t["pt"], t["net"]) == (60000, 40000, 3000, 200, 56800)
    # what the company is not under is not cut, and its numbers are not asked for
    assert c.get(f"{base}/settings", headers=h).json()["pt_on"] is True
    co = {"name": "Pay Co", "state": "Karnataka"}
    e4 = c.post(f"{base}/employees", headers=h, json={**new, "code": "E4"}).json()["id"]
    assert "UAN" in c.get(f"{base}/employees", headers=h).json()[3]["lacks"]
    assert c.put(f"{base}/settings", headers=h, json={**co, "pf_on": False, "esi_on": False, "pt_on": False}).status_code == 200
    t = c.post(f"{base}/try", headers=h, json={"state": "Karnataka", "parts": [part("basic", 40000), part("hra", 20000)]}).json()
    assert (t["pf"], t["esi"], t["pt"], t["net"]) == (0, 0, 0, 60000)
    assert all("UAN" not in e["lacks"] for e in c.get(f"{base}/employees", headers=h).json())
    assert c.put(f"{base}/settings", headers=h, json=co).status_code == 200
    assert c.delete(f"/api/payroll/employees/{e4}", headers=h).status_code == 200
    # the numbers that matter to a thief are not readable in the database
    with session_factory()() as db:
        set_tenant(db, None, True)
        raw = db.execute(text("select data::text || secret from pay_employees where id = :i"), {"i": asha["id"]}).scalar()
        assert "ABCDE1234F" not in raw and "123456789012" not in raw


def test_month_from_typing_to_approval(c, w):  # noqa: F811
    base, h, adm = f"/api/payroll/clients/{w['cid']}", w["paul"], w["admin"]
    nov = f"{base}/months/2026-11"
    assert c.put(f"{base}/settings", headers=h, json={"name": "Pay Co Pvt Ltd", "address": "Bengaluru", "state": "Karnataka", "pf_code": "BGBNG1234567000"}).status_code == 200
    m = c.get(nov, headers=h).json()
    assert m["status"] == "open" and [r["person"]["name"] for r in m["rows"]] == ["Asha R", "Ravi", "Meena"]
    assert "account" not in m["rows"][0]["person"] and "pan" not in m["rows"][0]["person"]
    ids = {r["person"]["code"]: r["employee_id"] for r in m["rows"]}
    asha, ravi, meena = m["rows"]
    assert (asha["gross"], asha["pf"], asha["esi"], asha["pt"], asha["net"]) == (90000, 3000, 0, 200, 86800)
    assert (ravi["gross"], ravi["pf"], ravi["esi"], ravi["pt"], ravi["net"]) == (20000, 2160, 135, 0, 17705)
    assert meena["gross"] == 16000 and meena["on_rolls"] == 15
    assert c.get(f"{base}/months/2026-03", headers=h).status_code == 400 and c.get(f"{base}/months/2030-01", headers=h).status_code == 400

    x = lambda **kw: {"rows": [{"employee_id": ids["E2"], **kw}]}  # noqa: E731
    assert c.put(nov, headers=h, json=x(off=2, tds=500, loan=1000)).status_code == 200
    assert c.put(nov, headers=h, json={"rows": [{"employee_id": 999999}]}).status_code == 409
    assert c.put(nov, headers=h, json=x(off=-1)).status_code == 422
    # the sheet comes back filled in, and an empty column leaves what was typed
    ws = load_workbook(io.BytesIO(c.get(f"{nov}/template.xlsx", headers=h).content)).active
    assert [v.value for v in ws[3]] == ["E2", "Ravi", 2, 0, 0, 0, 1000, 500]
    assert "not on the rolls" in upload(c, w, f"{nov}/upload", ["Employee number", "Overtime"], [["E9", 5]]).json()["detail"]
    assert upload(c, w, f"{nov}/upload", ["Employee number", "Overtime"], [["e2", 700]]).json() == {"employees": 1}
    m = c.get(nov, headers=h).json()
    assert m["rows"][1]["given"] == {"off": 2, "overtime": 700, "bonus": 0, "arrears": 0, "loan": 1000, "tds": 500} and m["status"] == "calculated"
    assert m["rows"][1]["gross"] == 16800 + 1867 + 700

    net = m["totals"]["net"]
    assert c.post(f"{nov}/approve", headers=h, json={"net": net}).status_code == 403  # Prepare can't approve
    level(c, w, "full")
    assert c.post(f"{nov}/approve", headers=h, json={"net": net - 1}).status_code == 409
    w["mid"] = c.post(f"{nov}/approve", headers=h, json={"net": net}).json()["id"]
    assert c.post(f"{nov}/approve", headers=h, json={"net": net}).status_code == 409
    assert c.put(nov, headers=h, json=x(off=0)).status_code == 409
    # locked: a later change of the salary or the rate leaves it alone
    assert c.put(f"/api/payroll/employees/{ids['E2']}/salary", headers=h, json={"starts": "2025-01-01", "parts": [{"kind": "basic", "name": "Basic", "amount": 99999}]}).status_code == 200
    got = c.get(nov, headers=h).json()
    assert got["totals"]["net"] == net and got["approved_by"] == "Paul" and got["rows"][1]["gross"] == m["rows"][1]["gross"]
    assert c.delete(f"/api/payroll/employees/{ids['E2']}", headers=h).status_code == 409
    assert c.put(f"/api/payroll/employees/{ids['E2']}/salary", headers=h, json={"starts": "2026-12-01", "parts": [{"kind": "basic", "name": "Basic", "amount": 27000}]}).status_code == 200
    assert c.put(f"/api/payroll/employees/{ids['E2']}/salary", headers=h, json={"starts": "2025-01-01", "parts": [{"kind": "basic", "name": "Basic", "amount": 18000}, {"kind": "hra", "name": "House rent allowance", "amount": 2000}]}).status_code == 200
    # Ravi was in ESI in November, so December keeps the cover although the pay is over the limit now
    dec = c.get(f"{base}/months/2026-12", headers=h).json()
    assert dec["rows"][1]["esi_covered"] and any("Salary changed" in p["text"] for p in dec["rows"][1]["points"])

    assert c.post(f"/api/payroll/months/{w['mid']}/reopen", headers=h).status_code == 403  # a firm admin's work
    assert c.post(f"/api/payroll/months/{w['mid']}/reopen", headers=adm).status_code == 200
    m = c.get(nov, headers=h).json()
    assert m["status"] == "calculated" and m["rows"][1]["given"]["loan"] == 1000
    assert c.post(f"{nov}/approve", headers=h, json={"net": m["totals"]["net"]}).status_code == 200


def test_files_and_payments(c, w):  # noqa: F811
    h, base = w["paul"], f"/api/payroll/months/{w['mid']}"
    see = lambda: c.get(f"/api/payroll/clients/{w['cid']}/months/2026-11", headers=h).json()  # noqa: E731
    m = see()
    due = {d["key"]: d for d in m["dues"]}
    assert set(due) == {"bank", "pf", "esi", "pt:Karnataka", "tds"} and due["pt:Karnataka"]["due"] == "2026-12-20" and due["pf"]["due"] == "2026-12-15"
    assert c.post(f"{base}/done", headers=h, json={"key": "pf", "done": True}).status_code == 200
    assert c.post(f"{base}/done", headers=h, json={"key": "nope", "done": True}).status_code == 404
    assert {d["key"] for d in see()["dues"] if d["done"]} == {"pf"}
    row = c.get("/api/payroll/companies?month=2026-11", headers=h).json()["companies"][0]
    assert row["status"] == "approved" and "PF file (ECR)" not in row["left"] and "Salary payment" in row["left"]

    ecr = c.get(f"{base}/file/pf", headers=h)
    lines = ecr.content.decode().split("\r\n")
    assert lines[0] == "100000000001#~#ASHA R#~#90000#~#25000#~#25000#~#25000#~#3000#~#2083#~#917#~#0#~#0" and lines[1].split("#~#")[9] == "2"
    r = c.get(f"{base}/file/esi", headers=h)  # Meena came in without an ESI number
    if r.status_code == 409:
        assert "Meena" in r.json()["detail"]
        eid = next(x["employee_id"] for x in m["rows"] if x["person"]["name"] == "Meena")
        one = c.get(f"/api/payroll/employees/{eid}", headers=h).json()
        assert c.put(f"/api/payroll/employees/{eid}", headers=h, json={**one, "esi_no": "2234567890"}).status_code == 200
        assert c.post(f"{base}/refresh-numbers", headers=h).json() == {"changed": 1}
        r = c.get(f"{base}/file/esi", headers=h)
    ws = load_workbook(io.BytesIO(r.content)).active
    assert ws["A2"].value == "1234567890" and ws["C2"].value == 28 and see()["totals"] == m["totals"]
    wb = load_workbook(io.BytesIO(c.get(f"{base}/file/bank", headers=h).content))
    assert wb["Bank"]["D2"].value == 86800 and wb["Bank"].max_row == 2 and wb["Pay another way"].max_row == 3
    reg = load_workbook(io.BytesIO(c.get(f"{base}/file/register", headers=h).content))
    assert reg.worksheets[0].max_row == 5 and reg["Salary entry"].max_row > 5
    assert c.get(f"{base}/file/pt:Karnataka", headers=h).status_code == 200 and c.get(f"{base}/file/pt:Nowhere", headers=h).status_code == 404
    slips = c.get(f"{base}/file/payslips", headers=h)
    assert slips.content[:4] == b"%PDF"
    from pypdf import PdfReader

    pdf = PdfReader(io.BytesIO(slips.content))
    t = pdf.pages[0].extract_text()
    assert len(pdf.pages) == 3 and "Pay Co Pvt Ltd" in t and "86,800" in t and "123456789012" not in t
    assert c.get(f"{base}/file/payslip-{m['rows'][0]['employee_id']}", headers=h).content[:4] == b"%PDF"


LEDGERS = "<ENVELOPE><BODY><DATA><COLLECTION>" + "".join(
    f'<LEDGER NAME="{n}"><GUID>s-{i}</GUID><PARENT>{p}</PARENT></LEDGER>' for i, (n, p) in enumerate((
        ("Salaries", "Office Costs"), ("Employer PF Contribution", "Office Costs"), ("Employer ESI Contribution", "Office Costs"), ("PF Payable", "Duties &amp; Taxes"),
        ("ESI Payable", "Duties &amp; Taxes"), ("Professional Tax Payable", "Duties &amp; Taxes"), ("TDS on Salary", "Duties &amp; Taxes"), ("Salary Payable", "Duties &amp; Taxes"),
        ("Rent", "Office Costs")))) + "</COLLECTION></DATA></BODY></ENVELOPE>"


def test_entry_goes_to_tally_once(c, w):  # noqa: F811
    adm, h, oid, base = w["admin"], w["paul"], w["oid"], f"/api/payroll/months/{w['mid']}"
    k = c.post("/api/admin/tally/connectors", headers=adm, json={"name": "Payroll PC"}).json()
    key = k["key"]
    pc = {"Authorization": f"Bearer {key}"}
    c.post("/api/tally-agent/hello", headers=pc, json={"version": "1.1.0", "tally_ok": True})
    while (j := _next(c, pc)):
        _answer(c, pc, j, COMPANIES)
    c.put(f"/api/admin/orgs/{oid}/tally-company", headers=adm, json={"company": "Other & Co"})
    c.post(f"/api/orgs/{oid}/tally/sync", headers=adm)
    while (j := _next(c, pc)):
        _answer(c, pc, j, {"groups": GROUPS, "ledgers": LEDGERS}[j["kind"]])

    e = c.get(f"{base}/entry", headers=h).json()
    got = {x["role"]: x for x in e["lines"]}
    assert e["books"] == "tally" and got["salaries"]["ledger"] == "Salaries" and got["net_pay"]["ledger"] == "Salary Payable" and got["pf_exp"]["ledger"] == "Employer PF Contribution"
    assert got["loans"]["ledger"] is None and got["pf_pay"]["ledger"] == "PF Payable" and got["pt_pay"]["ledger"] == "Professional Tax Payable" and got["tds_pay"]["ledger"] == "TDS on Salary"
    assert sum(x["amount"] for x in e["lines"] if x["side"] == "Dr") == sum(x["amount"] for x in e["lines"] if x["side"] == "Cr")
    pv = c.get(f"{base}/tally-preview", headers=h).json()
    assert pv["items"][0]["problem"] == "Choose the ledger for Staff loans" and pv["ready"] == 0
    assert c.put(f"{base}/ledgers", headers=h, json={"ledgers": {"loans": "Made up"}}).status_code == 400
    assert c.put(f"{base}/ledgers", headers=h, json={"ledgers": {"loans": "Rent"}}).status_code == 200
    (it,) = c.get(f"{base}/tally-preview", headers=h).json()["items"]
    assert not it["problem"] and sum(Decimal(x["amount"]) for x in it["entries"]) == 0 and it["voucher_type"] == "Journal"
    xml = c.get(f"{base}/tally-xml", headers=h)
    assert xml.status_code == 200 and "<DATE>20261130</DATE>" in xml.text and "Salary for November 2026" in xml.text

    assert c.post(f"{base}/tally-post", headers=h, json={"ids": [it["id"]], "company": "Wrong"}).status_code == 409
    assert c.post(f"{base}/tally-post", headers=h, json={"ids": [it["id"]], "company": "Other & Co"}).json()["queued"] == 1
    assert c.post(f"{base}/tally-post", headers=h, json={"ids": [it["id"]], "company": "Other & Co"}).json()["queued"] == 0
    assert c.post(f"/api/payroll/months/{w['mid']}/reopen", headers=adm).status_code == 409  # it is on its way
    assert _answer(c, pc, _next(c, pc), CREATED_PRIME)["status"] == "done"
    (it,) = c.get(f"{base}/tally-preview", headers=h).json()["items"]
    assert it["posted"]["status"] == "posted"
    assert c.get(f"{base}/tally-xml", headers=h).status_code == 409 and c.post(f"/api/payroll/months/{w['mid']}/reopen", headers=adm).status_code == 409
    assert c.get(f"{base}/zoho-preview", headers=h).status_code == 409
    # the Tally tests after this one use the same company, with a PC of their own
    assert c.put(f"/api/admin/orgs/{oid}/tally-company", headers=adm, json={"company": None}).status_code == 200
    assert c.delete(f"/api/admin/tally/connectors/{k['id']}", headers=adm).status_code == 200


def test_entry_for_zoho(c, w, monkeypatch):  # noqa: F811
    """The journal's body, and one post only."""
    from app.api import payroll as api
    from app.api import sales
    from app.zoho import connection

    h, base = w["paul"], f"/api/payroll/clients/{w['cid']}/months/2026-12"
    with session_factory()() as db:
        set_tenant(db, None, True)
        o = Org(firm_id=db.get(Org, w["oid"]).firm_id, client_id=w["cid"], name="Zoho side", provider="zoho")
        db.add(o)
        db.flush()
        roles = {"salaries": "Salaries", "pf_exp": "PF cost", "esi_exp": "ESI cost", "pf_pay": "PF due", "esi_pay": "ESI due", "pt_pay": "PT due", "net_pay": "Net due"}
        db.add_all(LedgerAccount(firm_id=o.firm_id, org_id=o.id, name=n, external_account_id=f"Z{i}", account_type="expense") for i, n in enumerate(roles.values()))
        zoid = o.id
        db.commit()
    real = api.sv.settings
    monkeypatch.setattr(api.sv, "settings", lambda db, cl: {**real(db, cl), "org_id": zoid, "ledgers": roles})
    monkeypatch.setattr(api, "_books", lambda ctx, cl: (ctx.db.get(Org, zoid), "zoho", roles))
    sent = []

    class Z:
        def post(self, path, body, **kw):
            sent.append((path, body))
            return {"journal": {"journal_id": "J1"}, "message": "ok"}

    monkeypatch.setattr(connection, "client_for", lambda db, oid: Z())
    monkeypatch.setattr(sales, "_scope_check", lambda *a: None)
    m = c.get(base, headers=h).json()
    r = c.post(f"{base}/approve", headers=h, json={"net": m["totals"]["net"]})
    assert r.status_code == 200, r.text
    mid = r.json()["id"]
    (it,) = c.get(f"/api/payroll/months/{mid}/zoho-preview", headers=h).json()["items"]
    assert not it["problem"], it
    r = c.post(f"/api/payroll/months/{mid}/zoho-post", headers=h, json={"refs": [it["ref"]]}).json()
    assert r["results"][0]["result"] == "posted", r
    assert c.post(f"/api/payroll/months/{mid}/zoho-post", headers=h, json={"refs": [it["ref"]]}).json()["results"][0]["result"] == "skipped"
    ((path, body),) = sent
    side = lambda s: sum(x["amount"] for x in body["line_items"] if x["debit_or_credit"] == s)  # noqa: E731
    assert path == "/journals" and body["journal_date"] == "2026-12-31" and side("debit") == side("credit") > 0
    # November can't be opened while December stands
    assert c.post(f"/api/payroll/months/{w['mid']}/reopen", headers=w["admin"]).status_code == 409


def test_rules_and_the_log(c, w):  # noqa: F811
    adm, h = w["admin"], w["paul"]
    rows = c.get("/api/payroll/rules", headers=h).json()["rules"]
    assert next(r for r in rows if r["kind"] == "pt" and r["state"] == "Karnataka")["confirmed"]
    new = {"kind": "pt", "state": "Kerala", "starts": "2026-04-01", "confirmed": True, "source": "https://example.com/x",
           "data": {"basis": "half_year", "months": [8, 2], "slabs": [{"from": 12000, "tax": 320}]}}
    assert c.put("/api/payroll/rules", headers=h, json=new).status_code == 403
    assert c.put("/api/payroll/rules", headers=adm, json={**new, "source": "javascript:x"}).status_code == 400
    assert c.put("/api/payroll/rules", headers=adm, json={**new, "data": {**new["data"], "months": [8, 9]}}).status_code == 400
    assert c.put("/api/payroll/rules", headers=adm, json={**new, "data": {"slabs": "x"}}).status_code == 400
    rid = c.put("/api/payroll/rules", headers=adm, json=new).json()["id"]
    assert c.put("/api/payroll/rules", headers=adm, json=new).json()["id"] == rid
    got = [r for r in c.get("/api/payroll/rules", headers=h).json()["rules"] if r["state"] == "Kerala"]
    assert len(got) == 1 and got[0]["in_use"] and got[0]["data"]["slabs"][0]["from"] == 12000
    assert c.delete(f"/api/payroll/rules/{rid}", headers=adm).status_code == 200

    with session_factory()() as db:
        set_tenant(db, None, True)
        log = [e for e in db.query(AuditEvent).filter(AuditEvent.client_id == w["cid"]) if e.action.startswith("payroll") or e.entity_type == "pay_month"]
        said = json.dumps([[e.before, e.after] for e in log], default=str)
        assert len(log) > 15 and not any(x in said for x in ("86800", "90000", "ABCDE1234F", "123456789012", "86,800", "amount"))
        assert db.query(PayEmployee).filter(PayEmployee.client_id == w["cid"]).count() == 3
