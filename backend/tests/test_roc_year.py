"""ROC > Compliances: the annual filing of a private limited company, with made-up names."""

import io
import zipfile
from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from docx import Document
from openpyxl import load_workbook

from app.roc import due as du
from app.roc import paper as pp
from app.roc import yearly as yr
from tests.test_roc import START, c, login, person, put, text  # noqa: F401  (c is the module's client fixture)

TODAY = date.today()
Y = max(du.FIRST_FY, du.fy_of(TODAY - timedelta(days=150)) - 1)
FY = du.fy(Y)
words = lambda data: " ".join(" ".join(x.text for x in Document(io.BytesIO(data)).element.body.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t") if x.text).split())  # noqa: E731


def test_words():
    assert yr.clock("15:05") == "3.05 p.m." and yr.clock("00:30") == "12.30 a.m." and yr.clock("12:00") == "12.00 p.m." and yr.clock(None) == "[time]"
    assert yr.nth(3) == "Third" and yr.nth(21) == "21st" and yr.nth(112) == "112th" and yr.day(date(2026, 8, 25), True) == "Tuesday, 25 August 2026"
    assert yr.paise("-1234567.5") == "(12,34,567.50)" and yr.joined(["a", "b", "c"]) == "a, b and c"
    assert yr.change(D(150), D(100)) == ", an increase of 50.00%" and yr.change(D(50), D(0)) == ""
    s = yr.sums({"revenue": "100", "other_income": "10", "expenses": "60", "depreciation": "5", "finance": "3", "exceptional": "2", "current_tax": "10", "deferred_tax": "-1"})
    assert (s["before_dep"], s["before_exc"], s["pbt"], s["pat"]) == (50, 42, 40, 31)


def test_answers_are_checked():
    assert yr.check_answer("emp_f", "1,200", set()) == "1200" and yr.check_answer("dividend", "0.50", set()) == "0.5" and yr.check_answer("sign1", 4, {4}) == 4 and yr.check_answer("fraud", "  ", set()) is None
    for k, v in (("emp_f", "1.5"), ("dividend", "-1"), ("dividend", "NaN"), ("dividend", "ten"), ("sign1", 5), ("icc", "maybe"), ("fraud", "x" * 4001), ("fraud", 5)):
        with pytest.raises(ValueError):
            yr.check_answer(k, v, {4})
    assert len(yr.left({}, True)) > len(yr.left({}, False)) > 20 and "aud_name" not in yr.left({}, True) and "aud_name" in [q.key for q in yr.left({"aud_ends": "yes"}, False)]


def test_figures_out_of_financial_statements():
    row = lambda i, cur, **k: {"id": i, "kind": "line", "label": i, "cur": cur, "pri": "0", **k}  # noqa: E731
    r = {"heads": {"revenue": {"cur": "1000", "pri": "0"}, "other_income": {"cur": "50", "pri": "0"}, "depreciation": {"cur": "40", "pri": "0"}, "finance": {"cur": "10", "pri": "0"}, "tax": {"cur": "60", "pri": "0"}}, "subs": {"tax_deferred": {"cur": "-5", "pri": "0"}}, "calc": {"profit": {"cur": "240", "pri": "0"}},
         "statements": {"bs": {"rows": [row("s_reserves", "700")]}, "pl": {"rows": [row("s_revenue", "1000"), row("profit", "240", kind="total")]}}}
    got = yr.from_statements(r)["cur"]
    s = yr.sums(got)
    assert s["pat"] == 240 and s["expenses"] == 700 and s["current_tax"] == 65 and s["deferred_tax"] == -5 and s["reserves"] == 700 and [x["total"] for x in yr.lines_of(r)] == [False, False, True]


def _own_format(lines):
    d = Document()
    d.sections[0].header.paragraphs[0].text = "Sample & Associates"
    for x in lines:
        d.add_paragraph(x)
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


def test_papers_in_word_pdf_and_own_format():
    es = [pp.E("logo"), pp.c("NAME <& CO>"), pp.p("One **two** [date] ₹5"), pp.t([["a", "b"], ["1", "[x y z]"]], [8, 8]), pp.BR, pp.sign(["A", "Director"]), pp.BR, pp.t([["a"], ["b"]], [16])]
    es[1].top = True
    assert pp.blanks(es) == ["date", "x y z"] and "One two [date] Rs. 5" in words(pp.word(es)) and "NAME <& CO>" in text(pp.pdf(es, "t", "a"))
    with pytest.raises(pp.tp.Bad):
        pp.check_format(_own_format(["nothing"]))
    mine = _own_format(["{Company}", "{CIN}", "{Text}", "End"])
    assert pp.check_format(mine) == ["Company", "CIN"]
    got = words(pp.in_format(mine, es, {"company": "Sample Foods", "cin": "U1"}))
    assert got.startswith("Sample Foods U1 One two") and got.endswith("End") and "NAME" not in got and "{" not in got


@pytest.fixture(scope="module")
def w(c):  # noqa: F811
    h = login(c, "admin@sreshta.local")
    cid = c.post("/api/admin/clients", headers=h, json={"name": "Year Foods Private Limited"}).json()["id"]
    made = {"admin": h, "co": cid, "base": f"/api/roc/clients/{cid}/years/{FY}"}
    for who, can in (("see", ["bills:view"]), ("make", ["bills:view", "bills:prepare"])):
        uid = c.post("/api/admin/users", headers=h, json={"name": who, "email": f"{who}@year.test", "password": "Something-1234"}).json()["id"]
        assert c.put(f"/api/admin/users/{uid}/grants", headers=h, json={"client_id": cid, "permissions": can}).status_code == 200
        made[who] = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": f"{who}@year.test", "password": "Something-1234"}).json()["token"]}
    assert c.put(f"/api/roc/clients/{cid}", headers=h, json=START).status_code == 200
    a, b = (person(c, h, cid, n, din=d, father="Parent Sample", address="2 Sample Street", pan=f"AAAP{n[0]}1111A") for n, d in (("Asha Sample", "00000001"), ("Bala Sample", "00000002")))
    put(c, made, cid, "capital", "2020-05-01", rows=[{"cls": "Equity", "face": 10, "shares": 20000}])
    put(c, made, cid, "allot", "2020-05-01", how="subscribed", cls="Equity", lines=[{"to": a, "shares": 6000}, {"to": b, "shares": 4000}])
    for i in (a, b):
        put(c, made, cid, "director_in", "2020-05-01", who=i, post="Director")
    put(c, made, cid, "auditor", "2021-09-30", name="Sample Auditors", frn="000000S", until="AGM of 2026")
    put(c, made, cid, "contract", date(Y, 8, 1), party="Sample Traders", director=a, terms="Market price", amount=500000, interest="Purchase of goods")
    return {**made, "a": a, "b": b}


NO = {"new_business": "no", "material": "no", "revised": "no", "remark": "no", "fraud": "no", "orders": "no", "s186": "no", "deposits": "no", "dir_loan": "no", "csr": "no", "subs": "no", "cost": "no", "iepf": "no", "rating": "no", "ibc": "no", "ots": "no", "failed": "no", "energy": "no", "tech": "no", "site": "no"}
SIDE = {"revenue": 20000000, "other_income": 100000, "expenses": 17000000, "depreciation": 400000, "finance": 200000, "current_tax": 600000, "deferred_tax": -20000, "reserves": 3000000}


def test_a_year_from_accounts_to_filing(c, w):  # noqa: F811
    base, h, see, make, a, b = w["base"], w["admin"], w["see"], w["make"], w["a"], w["b"]
    get = lambda: c.get(base, headers=see).json()  # noqa: E731
    step = lambda: [x["done"] for x in get()["steps"]]  # noqa: E731
    ok = lambda r: (r.status_code == 200 or pytest.fail(r.text)) and r.json()  # noqa: E731
    r = get()
    assert r["started"] is False and not any(step()) and r["figures"] is None and r["can"] == {"prepare": False, "approve": False} and len(r["left"]) > 30
    assert c.get(f"/api/roc/clients/{w['co']}/years/2024-25", headers=see).status_code == 404 and c.get(f"/api/roc/clients/{w['co']}/years/2025-27", headers=see).status_code == 404
    # nothing is made up: what isn't known is marked in every paper
    left = {p["key"]: p["left"] for p in r["papers"]}
    assert "What the company does" in left["report"] and left["lists"] == ["who signs", "DIN"]
    # the accounts, typed
    assert c.put(f"{base}/figures", headers=see, json={"cur": SIDE, "pri": SIDE}).status_code == 403
    ok(c.put(f"{base}/figures", headers=make, json={"cur": SIDE, "pri": {**SIDE, "revenue": 16000000, "expenses": 13500000}}))
    assert D(get()["figures"]["sums"]["cur"]["pat"]) == 1920000
    # the answers
    put_ = lambda **x: c.put(f"{base}/answers", headers=make, json={"answers": x})  # noqa: E731
    assert put_(sign1=a, sign2=a).status_code == 400 and put_(what=1).status_code == 400 and put_(icc="x").status_code == 400
    ok(put_(**NO))
    ok(put_(business="making packed foods", dividend="5", reserve="0", aud_ends="yes", aud_name="New Sample Auditors", aud_frn="000001S", aud_until="the Annual General Meeting of 2031", rpt="yes", rpt_adv="Nil", emp_f="3", emp_m="4", emp_t="0", icc="no", posh_in="0", posh_out="0", posh_left="0", maternity="yes", fx_in="0", fx_out="1000"))
    ok(put_(controls="yes", risk="prices of raw material", turnover="Packed foods, 100%", pay="Asha Sample, 6,00,000", sign1=a, sign2=b))
    r = get()
    assert r["left"] == [] and r["full"] is True
    # Board meetings: one in the first half of the year, recorded late, and the one for the accounts
    for on in (date(Y, 6, 10), date(Y, 12, 15)):
        put(c, w, w["co"], "meeting", on, type="Board", place="the registered office")
    r = get()
    bare = [m for m in r["meetings"] if m["id"] is None]
    assert len(bare) == 2 and r["checks"][0]["ok"] is True and "[" in next(x for x in r["sections"] if x["key"] == "meetings")["table"][1][3]
    on, agm_on = date(Y + 1, 5, 20), date(Y + 1, 6, 25)
    for m in bare:  # their papers come later
        mid = ok(c.post(f"{base}/meetings", headers=make, json={"type": "Board", "on": str(TODAY), "event": m["event"]}))["id"]
    assert c.post(f"{base}/meetings", headers=make, json={"type": "Board", "on": str(TODAY), "event": m["event"]}).status_code == 409
    assert c.get(f"/api/roc/meetings/{mid}", headers=see).json()["no"] == f"02/{FY}" and c.delete(f"/api/roc/meetings/{mid}", headers=make).status_code == 403
    new = lambda **x: c.post(f"{base}/meetings", headers=make, json=x)  # noqa: E731
    assert new(type="Board", on=str(date(Y + 1, 3, 1)), accounts=True).status_code == 400 and new(type="Board", on="2019-01-01").status_code == 400
    board = ok(new(type="Board", on=str(on), accounts=True))["id"]
    agm = ok(new(type="AGM", on=str(agm_on)))["id"]
    assert new(type="Board", on=str(on), accounts=True).status_code == 409 and new(type="AGM", on=str(agm_on)).status_code == 409
    one = lambda i: c.get(f"/api/roc/meetings/{i}", headers=see).json()  # noqa: E731
    m = one(board)
    assert [x["key"] for x in m["data"]["items"]] == ["last", "interest", "accounts", "dividend", "report", "auditor", "agm", "filing"] and m["no"] == f"01/{du.fy(Y + 1)}" and len(m["data"]["present"]) == 2
    assert "Rs. 5 on each share, amounting to Rs. 50,000" in m["told"][3]["resolution"] and "FY" not in m["told"][1]["resolution"]
    save = lambda i, on, d, who=make: c.put(f"/api/roc/meetings/{i}", headers=who, json={"on": str(on), "data": d})  # noqa: E731
    d = {**m["data"], "chair": a, "start": "11:00", "end": "12:00", "place": "the registered office", "notice_on": str(on - timedelta(days=8)), "others": "Ravi Sample, Accountant"}
    assert save(board, on, d, see).status_code == 403 and save(board, on, {**d, "chair": 99999}).status_code == 400 and save(board, on, {**d, "end": "10:00"}).status_code == 400 and save(board, on, {**d, "x": 1}).status_code == 400
    ok(save(board, on, d))
    held = lambda i, who=h, really=True: c.post(f"/api/roc/meetings/{i}/held", headers=who, json={"really": really})  # noqa: E731
    assert held(board, make).status_code == 403 and held(board, really=False).status_code == 400
    assert c.get(f"/api/roc/meetings/{board}/extract.pdf?items=2", headers=see).status_code == 409
    alone = {**d, "present": [{"who": a}, {"who": b, "how": "absent"}]}
    ok(save(board, on, alone))
    assert "quorum" in held(board).json()["detail"]
    ok(save(board, on, d))
    ok(held(board))
    assert held(board).status_code == 409 and save(board, on + timedelta(days=1), d).status_code == 403
    # the words were kept: an answer changed later doesn't change what was resolved
    assert "the registered office" in one(board)["told"][6]["resolution"] and one(board)["data"]["items"][2]["resolution"].startswith("RESOLVED THAT under section 134")
    got = text(c.get(f"/api/roc/meetings/{board}/papers/m{board}-minutes.pdf", headers=see).content)
    assert "MINUTES OF MEETING NO. 01/" in got and "11.00 a.m." in got and "Ravi Sample" in got and "No leave of absence" in got and "passed unanimously" in got
    got = words(c.get(f"/api/roc/meetings/{board}/extract.docx?items=2,7&by={a}&on={TODAY}", headers=see).content)
    assert "CERTIFIED TRUE COPY" in got and "Form AOC-4" in got and "dividend" not in got and "DIN: 00000001" in got
    for bad in ("items=", "items=99", "items=0", f"items=2&by={a}&on={on - timedelta(days=1)}", f"items=2&on={TODAY + timedelta(days=1)}", "items=2&by=99999", "items=x"):
        assert c.get(f"/api/roc/meetings/{board}/extract.pdf?{bad}", headers=see).status_code == 400, bad
    # the AGM
    m = one(agm)
    assert [x["key"] for x in m["data"]["items"]] == ["adopt", "dividend", "auditor"] and m["shares"] == {str(a): 6000, str(b): 4000} and any("21 clear days" in x["text"] for x in m["checks"])
    d = {**m["data"], "chair": a, "start": "11:00", "end": "11:45", "notice_on": str(agm_on - timedelta(days=24)), "items": [{**x, "by": a, "second": b} for x in m["data"]["items"]] + [{"key": "own", "title": "Borrowing", "note": "Money is needed.", "resolution": "RESOLVED THAT the Board may borrow.", "kind": "special", "by": b, "second": a}]}
    ok(save(agm, agm_on, d))
    notice = words(c.get(f"/api/roc/meetings/{agm}/papers/m{agm}-notice.docx", headers=see).content)
    assert "EXPLANATORY STATEMENT" in notice and "Special business" in notice and "a special resolution" in notice and "MAP TO THE VENUE" in notice
    ok(held(agm))
    r = get()
    assert r["forms"]["aoc4"]["by"] >= str(agm_on + timedelta(days=30)) and next(x for x in r["aoc4"] if x["label"] == "Date of the AGM")["value"] == f"{agm_on:%d/%m/%Y}"
    got = text(c.get(f"/api/roc/meetings/{agm}/papers/m{agm}-minutes.pdf", headers=see).content)
    assert "SIXTH ANNUAL GENERAL MEETING" in got.upper() and "proposed by Asha Sample and seconded by Bala Sample" in got and "100.00% of the shares" in got
    # the report: the format of the office, with the rules now in force
    got = text(c.get(f"{base}/papers/report.pdf", headers=see).content)
    for x in ("DIRECTORS' REPORT", "FINANCIAL SUMMARY", "2,00,00,000.00", "an increase of 25.00%", "AOC-2", "Sample Traders", "MATERNITY BENEFIT", "Internal Committee", "19,20,000.00", f"10/06/{Y}"):
        assert x in got, x
    assert "MGT-9" not in got and not [p for p in r["papers"] if p["key"] == "report" and p["left"] and "attendance" not in "".join(p["left"])]
    ok(c.put(f"{base}/report", headers=make, json={"key": "hr", "text": "People were happy."}))
    assert "People were happy." in words(c.get(f"{base}/papers/report.docx", headers=see).content)
    ok(c.put(f"{base}/report", headers=make, json={"key": "hr", "text": None}))
    assert c.put(f"{base}/report", headers=make, json={"key": "zz", "text": ""}).status_code == 404
    ok(put_(format="short"))
    short = text(c.get(f"{base}/papers/report.pdf", headers=see).content)
    assert "rule 8A" in short and "CREDIT RATING" not in short and "MATERNITY" in short
    ok(put_(format="full"))
    # all of it in one zip, and the sheets
    z = zipfile.ZipFile(io.BytesIO(c.get(f"{base}/papers.zip", headers=see).content))
    names = z.namelist()
    assert len(names) == len(set(names)) == 2 * len(r["papers"]) + 2 and "The year/Form MBP-1 of each Director.pdf" in names and f"Filing/MGT-7A {FY}.xlsx" in names
    assert load_workbook(io.BytesIO(c.get(f"{base}/aoc4.xlsx", headers=see).content)).active.max_row > 30 and c.get(f"{base}/papers/x.pdf", headers=see).status_code == 404
    # signed papers lock what was signed
    pdf = {"file": ("s.pdf", z.read("The year/Form MBP-1 of each Director.pdf"), "application/pdf")}
    for k in ("accounts", "audit", "report"):
        ok(c.post(f"{base}/files/{k}", headers=make, files=pdf))
    fid = ok(c.post(f"/api/roc/meetings/{agm}/files", headers=make, files=pdf))["id"]
    assert save(agm, agm_on, d).status_code == 403  # only a Super Admin, with the reason, also when the signed minutes are kept
    ok(c.put(f"/api/roc/meetings/{agm}", headers=h, json={"on": str(agm_on), "data": d, "why": "Time of the end"}))
    assert c.post(f"/api/roc/meetings/{agm}/undo", headers=h, json={"reason": "Wrong day"}).status_code == 409
    assert c.delete(f"/api/roc/files/{fid}", headers=make).status_code == 403
    put(c, w, w["co"], "auditor", agm_on, name="New Sample Auditors")
    assert step() == [True] * 8 + [False, False]
    done = f"/api/roc/clients/{w['co']}/done"
    for k in ("aoc4", "mgt7"):
        ok(c.put(done, headers=make, json={"key": f"{k}:{FY}", "on": str(TODAY), "srn": "ZZ1"}))
    assert all(step()) and put_(risk="x").status_code == 409 and c.put(f"{base}/figures", headers=make, json={"cur": SIDE, "pri": SIDE}).status_code == 409
    row = next(x for x in c.get(f"/api/roc/compliances?fy={FY}", headers=see).json()["companies"] if x["id"] == w["co"])
    assert row["left"] == 0 and row["accounts"] and row["agm"] == {"on": str(agm_on), "held": True} and {x["state"] for x in row["forms"]} == {"done"}
    assert c.delete(f"/api/roc/files/{fid}", headers=h).status_code == 200 and c.post(f"/api/roc/meetings/{agm}/undo", headers=h, json={"reason": "Wrong day"}).status_code == 409
    for k in ("aoc4", "mgt7"):
        assert c.delete(f"{done}/{k}:{FY}", headers=make).status_code == 403
        ok(c.delete(f"{done}/{k}:{FY}", headers=h))
    # recorded by mistake: undone, and the company record forgets the AGM too
    assert c.post(f"/api/roc/meetings/{agm}/undo", headers=make, json={"reason": "Wrong day"}).status_code == 403
    ok(c.post(f"/api/roc/meetings/{agm}/undo", headers=h, json={"reason": "Wrong day"}))
    assert one(agm)["held"] is False and not any(x["type"] == "AGM" for x in c.get(f"/api/roc/clients/{w['co']}", headers=h).json()["meetings"])
    ok(c.delete(f"/api/roc/meetings/{agm}", headers=make))


def test_answers_that_seldom_change_are_carried(c, w):  # noqa: F811
    nxt = f"/api/roc/clients/{w['co']}/years/{du.fy(Y + 1)}"
    r = c.get(nxt, headers=w["see"]).json()
    assert r["started"] is False and r["answers"]["business"] == "making packed foods" and "fraud" not in r["answers"] and "fraud" in r["left"]
    assert [m["fy"] for m in r["meetings"]] == [FY]  # held in this year, for the accounts of the last one


def test_other_types_and_strangers(c, w):  # noqa: F811
    h = w["admin"]
    llp = c.post("/api/admin/clients", headers=h, json={"name": "Year Partners LLP"}).json()["id"]
    assert c.put(f"/api/roc/clients/{llp}", headers=h, json={**START, "type": "llp"}).status_code == 200
    assert c.get(f"/api/roc/clients/{llp}/years/{FY}", headers=h).status_code == 400 and c.get(f"/api/roc/clients/{llp}/years/{FY}", headers=w["see"]).status_code == 403
    got = c.get("/api/roc/compliances", headers=h).json()["companies"]
    assert [x["form"] for x in next(x for x in got if x["id"] == llp)["forms"]] and "left" not in next(x for x in got if x["id"] == llp)
    assert llp not in [x["id"] for x in c.get("/api/roc/compliances", headers=w["see"]).json()["companies"]]


def test_the_firms_own_format(c, w):  # noqa: F811
    h, put_ = w["admin"], lambda data, who=w["admin"], name="x.docx": c.put("/api/roc/format", headers=who, files={"file": (name, data, "application/octet-stream")})
    mine = _own_format(["{Company}", "{Text}", "Office of Sample"])
    assert put_(mine, w["make"]).status_code == 403 and "{Text}" in put_(_own_format(["x"])).json()["detail"] and put_(b"x,y", name="x.csv").status_code == 400
    assert put_(mine).status_code == 200 and c.get("/api/roc/format", headers=w["see"]).json() == {"name": "x.docx", "has": ["Company"], "can_change": False}
    got = words(c.get(f"{w['base']}/papers/report.docx", headers=h).content)
    assert got.startswith("Year Foods Private Limited") and got.endswith("Office of Sample")
    assert "Office of Sample" not in words(c.get(f"{w['base']}/papers/dir8.docx", headers=h).content)
    assert c.get("/api/roc/format/file", headers=h).content == mine and c.get("/api/roc/rules", headers=h).status_code == 200 and c.get("/api/roc/companies", headers=h).status_code == 200
    assert c.delete("/api/roc/format", headers=w["make"]).status_code == 403 and c.delete("/api/roc/format", headers=h).status_code == 200 and c.get("/api/roc/format", headers=h).json()["name"] is None


def test_figures_are_taken_from_financial_statements(c, w):  # noqa: F811
    from tests.test_statements import BOOKS, _tb_file

    h, cid, base = w["admin"], w["co"], w["base"]
    org = c.post(f"/api/admin/clients/{cid}/orgs", headers=h, json={"name": "Year Foods"})
    assert org.status_code == 200, org.text
    r = c.post(f"/api/clients/{cid}/fs-sets", headers=h, json={"org_id": org.json()["id"], "period_from": f"{Y}-04-01", "period_to": f"{Y + 1}-03-31"})
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    take = lambda who=h: c.post(f"{base}/figures/take", headers=who, json={"set": sid})  # noqa: E731
    assert take(w["make"]).status_code == 403 and take().status_code == 409 and c.get(base, headers=w["make"]).json()["books"] == []
    for which, col in (("cur", 2), ("pri", 3)):
        t = c.post(f"/api/fs-sets/{sid}/tb/{which}/upload", headers=h, files={"file": ("tb.xlsx", _tb_file(BOOKS, col), "application/octet-stream")}).json()
        if t["status"] == "pending":
            assert c.post(f"/api/fs-tbs/{t['id']}/accept", headers=h).status_code == 200
    assert c.post(f"/api/fs-sets/{sid}/mappings/accept-suggestions", headers=h, json={}).status_code == 200
    there = c.get(f"/api/fs-sets/{sid}", headers=h).json()["result"]
    assert take().status_code == 200
    r = c.get(base, headers=h).json()
    s = r["figures"]["sums"]
    assert [b["id"] for b in r["books"]] == [sid] and r["figures"]["source"] == "draft" and r["figures"]["lines"] > 10 and any("not final" in x["text"] for x in r["checks"])
    for k in ("cur", "pri"):
        assert D(s[k]["pat"]) == D(there["calc"]["profit"][k]), (k, s[k])
    assert D(s["cur"]["revenue"]) == 2400000 and D(s["cur"]["depreciation"]) == 20000 and D(s["cur"]["reserves"]) > 0
    assert any(x["part"] == "Balance sheet" and "Trade receivables" in x["label"] for x in r["aoc4"])
