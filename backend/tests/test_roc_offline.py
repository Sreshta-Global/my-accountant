"""Filling MCA's offline Excel. The workbooks here are made up, and name their boxes in hidden columns the way MCA's do."""

import base64
import io
import zipfile
from datetime import date

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Protection
from openpyxl.worksheet.datavalidation import DataValidation

from app.roc import due as du
from app.roc import offline as of
from app.roc import yearly as yr
from tests.test_roc import START, c, login, person, put  # noqa: F401  (c is the module's client fixture)

Y = max(du.FIRST_FY, du.fy_of(date.today()) - 2)
FY, CIN = du.fy(Y), START["cin"].upper()
NAMES = {"mgt7a": "FORM NO. MGT-7A", "aoc4": "Form No. AOC-4", "board": "Extract of Board’s Report", "auditor": "Extract of Auditor’s Report (Standalone)"}


def book(form, boxes, tables=(), name="", limits=()):
    """boxes: (target, cell, open, value); tables: (name, first row, rows, {field: (rows below, column)})"""
    wb = Workbook()
    wb.active.title = "ReadMe"
    ws = wb.create_sheet("FORM")
    ws["B2"] = name or NAMES[form]
    ws["B9"] = "=COUNTA(C10:C12)"
    heads = ["target", "type", "valueToRef", "editable", "linkedRef", "sectionName", "collectionProperty", "multiline", "startRow", "startCol", "actualEndRow", "sectionName", "fieldName", "collectionProperty", "startRowOffset", "valueColumn"]
    for i, x in enumerate(heads):
        ws.cell(1, 27 + i, x)

    def cell(at, open_, v=None):
        ws[at].number_format, ws[at].protection, ws[at].value = "@", Protection(locked=not open_), v
    for i, (k, at, open_, v) in enumerate(boxes, 2):
        cell(at, open_, v)
        ws.cell(i, 27, of.PRE + k)
        ws.cell(i, 29, f"={at}")
    j = 2
    for i, (t, a, n, cols) in enumerate(tables, 2):
        for k, v in enumerate((t, "x", False, a, "B", a + n)):
            ws.cell(i, 32 + k, v)
        for f, (down, col) in cols.items():
            for k, v in enumerate((t, f, "x", down, col)):
                ws.cell(j, 38 + k, v)
            j += 1
            for y in range(n):
                cell(f"{col}{a + y + down}", True)
    for at, n in limits:
        dv = DataValidation(type="textLength", operator="lessThanOrEqual", formula1=str(n))
        dv.add(at)
        ws.add_data_validation(dv)
    ws.protection.sheet = True
    b = io.BytesIO()
    wb.save(b)
    return with_texts(b.getvalue())


def with_texts(data):
    """MCA's files keep their words in one shared list, which some versions of openpyxl leave out."""
    z = zipfile.ZipFile(io.BytesIO(data))
    if "xl/sharedStrings.xml" in z.namelist():
        return data
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as new:
        for n in z.namelist():
            new.writestr(n, z.read(n).replace(b"</Types>", b'<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/></Types>') if n == "[Content_Types].xml" else z.read(n))
        new.writestr("xl/sharedStrings.xml", '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="1" uniqueCount="1"><si><t>x</t></si></sst>')
    return b.getvalue()


def zipped(**files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for k, v in files.items():
            z.writestr(k.replace("_xlsx", ".xlsx"), v)
    return b.getvalue()


BOARD = book("board", [("webAddress", "M10", True, None), ("directorResponsibilityStatement", "B36", True, None), ("noOfBoardMeetingHeld", "M17", False, "1"), ("fraudReportedByAuditors", "B39", True, None), ("declaration.pan", "J266", True, None), ("detInResOfAdequacy", "B173", True, None)],
             [("BoardMeetingDetails", 21, 1, {"dateOfMeeting": (0, "C"), "totalNoOfDirectors": (0, "F"), "noOfDirectorAttended": (0, "I")})], limits=[("B36", 1000), ("B39", 10)])


def test_reading_and_writing_leaves_the_rest_alone():
    s = of.read("x.xlsx", BOARD)
    assert s.form == "board" and s.boxes["webAddress"].open and not s.boxes["noOfBoardMeetingHeld"].open and s.boxes["fraudReportedByAuditors"].limit == 10 and s.tables["BoardMeetingDetails"].rows == [21]
    assert of.write(s) is BOARD
    s.set("webAddress", "Web", "https://a.example/?a=1&b=<2>\x07")
    s.set("noOfBoardMeetingHeld", "Count", 3)  # locked, and not the same
    s.set("fraudReportedByAuditors", "Fraud", "much too long a text")
    s.set("detInResOfAdequacy", "Controls", "Say [what is not known].", "Answer it")
    s.set("declaration.pan", "DIN", "", "Add it")
    assert s.differs == [{"cell": "M17", "what": "Count", "mca": "1", "app": "3"}] and [x["cell"] for x in s.left] == ["B39", "B173", "J266"] and "20 characters" in s.left[0]["why"] and set(s.put) == {"M10"}
    out = of.write(s)
    a, b = zipfile.ZipFile(io.BytesIO(BOARD)), zipfile.ZipFile(io.BytesIO(out))
    assert a.namelist() == b.namelist() and {n for n in a.namelist() if a.read(n) != b.read(n)} == {"xl/sharedStrings.xml", s.path}
    x, y = load_workbook(io.BytesIO(BOARD))["FORM"], load_workbook(io.BytesIO(out))["FORM"]
    assert {q.coordinate for r in y.iter_rows() for q in r if q.value != x[q.coordinate].value} == {"M10"} and y["M10"].value == "https://a.example/?a=1&b=<2>" and y["M10"].number_format == "@" and y.protection.sheet and y["B9"].value == "=COUNTA(C10:C12)"


def test_what_is_refused():
    for data in (b"not a zip", zipped(a=b"x")[:30]):
        with pytest.raises(of.Unreadable):
            list(of.unpack("x.zip", data))
    assert [n for n, _ in of.unpack("x.zip", zipped(a_xlsx=BOARD, b=b"1"))] == ["a.xlsx"] and [n for n, _ in of.unpack("b.xlsx", BOARD)] == ["b.xlsx"]
    for name in ("Form No. MGT-7", "Form No. AOC-4 CFS", "Something else"):
        with pytest.raises(of.Unreadable, match="can't be filled here"):
            of.read("x.xlsx", book("aoc4", [], name=name))
    with pytest.raises(of.Unreadable, match="not an offline Excel"):
        of.read("x.xlsx", b"x")
    assert of.same("50,000", "50000.00") and of.same("A  b", "a B") and not of.same("1", "x")
    for k, v in (("nic", "6"), ("nic", "ab"), ("prod4", "12345"), ("goods", "other"), ("sh_f", "1.5")):
        with pytest.raises(ValueError):
            yr.check_answer(k, v, set())
    assert yr.check_answer("nic", "62", set()) == "62" and yr.check_answer("goods", "made", set()) == "made"


@pytest.fixture(scope="module")
def w(c):  # noqa: F811
    h = login(c, "admin@sreshta.local")
    cid = c.post("/api/admin/clients", headers=h, json={"name": "Offline Foods Private Limited"}).json()["id"]
    assert c.put(f"/api/roc/clients/{cid}", headers=h, json=START).status_code == 200
    a, b = (person(c, h, cid, n, din=d, father="Parent Sample", address="2 Sample Street", pan=f"AAAP{n[0]}2222A") for n, d in (("Chitra Sample", "00000003"), ("Dev Sample", "00000004")))
    made = {"admin": h, "make": h, "ok": h}
    put(c, made, cid, "capital", "2020-05-01", rows=[{"cls": "Equity", "face": 10, "shares": 20000}])
    put(c, made, cid, "allot", "2020-05-01", how="subscribed", cls="Equity", lines=[{"to": a, "shares": 6000}, {"to": b, "shares": 4000}])
    for i in (a, b):
        put(c, made, cid, "director_in", "2020-05-01", who=i, post="Director")
    return {"h": h, "co": cid, "a": a, "b": b, "base": f"/api/roc/clients/{cid}/years/{FY}"}


def files(cin=CIN, to=None):
    eq = [(f"equity{col}.{k}", f"{x}{row}", True, None) for col, x in (("NumberOfShares", "F"), ("SharesTotalNominalAmount", "H"), ("SharesTotalPaidUpAmount", "K")) for k, row in (("beginningOfYear", 123), ("rightsIssue", 125))]
    shares = [(f"{s}EquityNumShares.{g}", f"{x}{200 + i}", True, None) for s, x in (("promoters", "I"), ("public", "L")) for i, g in enumerate(of.GROUPS)]
    mgt = book("mgt7a", [("cin", "N12", False, cin), ("financialYearToDate", "N16", False, to or f"31/03/{Y + 1}"), ("turnover", "N227", True, None), ("netWorthOfCompany", "N229", True, None), ("dINPANMemNo", "N414", True, None), ("indvFemaleSH", "G286", True, None), ("indvMaleSH", "G287", True, None), *eq, *shares],
               [("BusinessActivites", 73, 1, {"mainActivityGroupCode": (0, "C"), "businessActivityCode": (0, "I")}), ("PromoterDetails", 296, 3, {"beginningYear": (0, "E"), "endYear": (0, "H")})])
    keys = ["s_capital", "s_reserves", "s_trade_rec", "s_cash"]
    bs = [(f"balanceSheet.{of.SHEET[k]}{e}", f"{x}{204 + i}", True, None) for i, k in enumerate(keys) for e, x in (("InCurrentDate", "G"), ("InPreviousDate", "J"))]
    aoc = book("aoc4", [("cin", "B18", False, cin), *bs, ("statementOfProfitAndLoss.currentDomesticsaleOrSupplyOfServices", "G451", True, None), ("statementOfProfitAndLoss.currentDomesticsaleOfGoodsManufactured", "G449", True, None), ("statementOfProfitAndLoss.currentotherExpenses", "G475", True, None)])
    end = f"_{CIN}_{Y}-{Y + 1}_20270103.xlsx"
    return {f"MGT-7A{end}": mgt, f"AOC-4{end}": aoc, f"EDIRECTOR{end}": BOARD, f"EAUDITOR Standalone{end}": book("auditor", [("opinionOfTheAuditor1", "B13", True, None)])}


def send(c, w, fs):  # noqa: F811
    return c.post(w["base"] + "/offline", headers=w["h"], files=[("files", (k, v, "application/octet-stream")) for k, v in fs.items()])


def opened(r):
    z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["zip"])))
    return {n.split("_")[0].split(" ")[0]: load_workbook(io.BytesIO(z.read(n)))["FORM"] for n in z.namelist()}


def test_filling_for_a_company(c, w):  # noqa: F811
    h, base = w["h"], w["base"]
    fs = files()
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for k, v in fs.items():
            z.writestr(k, v)
    r = send(c, w, {"mca.zip": b.getvalue()})
    assert r.status_code == 200, r.text
    r = r.json()
    got = {x["form"]: x for x in r["forms"]}
    assert set(got) == {"mgt7a", "aoc4", "board", "auditor"} and r["name"].startswith("MGT-7A and AOC-4") and got["auditor"]["filled"] == 0
    # nothing is known yet, so it is listed and not made up
    assert opened(r)["AOC-4"]["G204"].value is None and any("accounts" in x["why"] for x in got["aoc4"]["left"]) and any(x["what"] == "Turnover" for x in got["mgt7a"]["left"]) and any("NIC" in x["why"] for x in got["mgt7a"]["left"])
    answers = {"nic": "10", "prom": "yes", "resident": "yes", "sh_f": "1", "sh_t": "0", "goods": "made", "fx_in": "0", "fraud": "no", "controls": "yes", "sign1": w["a"], "site": "https://sample.example"}
    assert c.put(f"{base}/answers", headers=h, json={"answers": answers}).status_code == 200
    # the figures come out of Financial statements
    from tests.test_statements import BOOKS, _tb_file
    org = c.post(f"/api/admin/clients/{w['co']}/orgs", headers=h, json={"name": "Offline Foods"}).json()["id"]
    sid = c.post(f"/api/clients/{w['co']}/fs-sets", headers=h, json={"org_id": org, "period_from": f"{Y}-04-01", "period_to": f"{Y + 1}-03-31"}).json()["id"]
    for which, col in (("cur", 2), ("pri", 3)):
        t = c.post(f"/api/fs-sets/{sid}/tb/{which}/upload", headers=h, files={"file": ("tb.xlsx", _tb_file(BOOKS, col), "application/octet-stream")}).json()
        if t["status"] == "pending":
            assert c.post(f"/api/fs-tbs/{t['id']}/accept", headers=h).status_code == 200
    assert c.post(f"/api/fs-sets/{sid}/mappings/accept-suggestions", headers=h, json={}).status_code == 200
    res = c.get(f"/api/fs-sets/{sid}", headers=h).json()["result"]
    assert c.post(f"{base}/figures/take", headers=h, json={"set": sid}).status_code == 200
    line = {y["id"]: y for k in ("bs", "pl") for y in yr.flat(res["statements"][k])}
    at = lambda k, q="cur": of.money(of.D(str(line[k][q])))  # noqa: E731
    profit = of.D(str(res["calc"]["profit"]["cur"]))
    r = send(c, w, fs).json()
    got, x = {y["form"]: y for y in r["forms"]}, opened(r)
    m, a, d = x["MGT-7A"], x["AOC-4"], x["EDIRECTOR"]
    assert (m["N227"].value, m["N229"].value, m["N414"].value, m["C73"].value, m["I73"].value) == (at("s_revenue"), of.money(of.D(at("s_reserves")) + 100000), "00000003", "C", "10")
    assert (m["F123"].value, m["H123"].value, m["K123"].value, m["F125"].value) == ("10000", "100000.00", "100000.00", None) and (m["I200"].value, m["L200"].value, m["E296"].value, m["H296"].value, m["G286"].value, m["G287"].value) == ("10000", "0", "2", "2", "1", "1")
    assert (a["G204"].value, a["J204"].value, a["G205"].value, a["G206"].value, a["G207"].value) == (at("s_capital"), at("s_capital", "pri"), at("s_reserves"), at("s_trade_rec"), at("s_cash")) and profit
    sub = lambda k: of.D(str(res["subs"].get(k, {"cur": 0})["cur"]))  # noqa: E731
    assert (a["G449"].value, a["G451"].value, a["G475"].value) == (of.money(sub("rev_products")), of.money(sub("rev_services")), of.money(of.D(at("s_other_exp")) - sub("oe_audit") - sub("oe_insurance") - sub("oe_power")))
    assert d["M10"].value == "https://sample.example" and len(d["B36"].value) <= 1000 and d["B39"].value is None and d["C21"].value is None and any("Board meetings" in t for t in got["board"]["look"])
    assert not any("The profit" in t for t in got["aoc4"]["look"]), got["aoc4"]["look"]


def test_wrong_files_are_refused(c, w):  # noqa: F811
    name = f"MGT-7A_{CIN}_{Y}-{Y + 1}_20270103.xlsx"
    one = files()[name]
    for fs, say in (({name: files(cin="U10799KA2019PTC999999")[name]}, "not of Offline Foods"), ({name: files(to=f"31/03/{Y}")[name]}, "is for the year ended"), ({f"MGT-7A_{CIN}_{Y - 1}-{Y}_20270103.xlsx": one}, "is for the year"), ({"EDIRECTOR.xlsx": BOARD}, "whose file"),
                    ({name: one, "b" + name: one}, "Upload only the latest"), ({"a.zip": zipped(a=b"x")}, "no Excel file"), ({"a.pdf": b"%PDF"}, "can't be opened")):
        r = send(c, w, fs)
        assert r.status_code == 409 and say in r.json()["detail"], r.text
    assert c.post(w["base"] + "/offline", files=[("files", (name, one))]).status_code == 401
