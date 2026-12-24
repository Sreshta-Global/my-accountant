"""Fixed asset register: book depreciation (SLM / WDV, change of life), Income Tax blocks (rates by date, half rate,
sales), the Excel template, and the API with the check against the books."""

import io
from datetime import date
from decimal import Decimal

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.fa import sources
from app.fa.engine import book_history, book_year, it_blocks
from app.fa.rates import Rates
from app.main import app

from tests.test_statements import BOOKS, _tb_file, login

D = Decimal
Y = (date(2025, 4, 1), date(2026, 3, 31))


def test_slm_whole_years_and_pro_rata():
    a = {"id": 1, "cost": "100000", "acquired": "2023-04-01", "cls": "ppe_computers"}
    h = book_history(a, *Y, Rates(), "slm")
    assert [r["dep"] for r in h] == [D("31666.67"), D("31666.67"), D("31666.66")]  # 95% over 3 years, never below residual
    assert h[-1]["close_dep"] == D("95000.00")
    half = {"id": 2, "cost": "36500", "acquired": "2025-10-01", "cls": "ppe_furniture"}  # 10 years, 182 of 365 days
    assert book_year(half, *Y, Rates(), "slm")["dep"] == D("1729.00")


def test_change_of_life_spreads_what_is_left():
    a = {"id": 1, "cost": "100000", "acquired": "2023-04-01", "cls": "ppe_computers"}
    r = Rates({"book_rates": [{"cls": "ppe_computers", "from": "2025-04-01", "life": "4", "residual": "5"}]})
    h = book_history(a, date(2026, 4, 1), date(2027, 3, 31), r, "slm")
    assert [x["dep"] for x in h] == [D("31666.67"), D("31666.67"), D("15833.33"), D("15833.33")]


def test_wdv_and_own_rate():
    a = {"id": 1, "cost": "100000", "acquired": "2025-04-01", "cls": "ppe_plant"}
    y = book_year(a, *Y, Rates(), "wdv")
    assert D("18000") < y["dep"] < D("18200")  # 1 - 0.05^(1/15) = 18.1%
    own = book_year({**a, "rate": "25"}, *Y, Rates(), "wdv")
    assert own["dep"] == D("25000.00")


def test_opening_from_sheet_and_books_override_and_sale():
    a = {"id": 1, "cost": "180000", "acquired": "2020-04-01", "cls": "ppe_furniture",
         "opening": {"as_at": "2025-03-31", "acc_dep": "40000"}}
    y = book_year(a, *Y, Rates(), "slm")
    assert y["open_dep"] == D("40000") and y["dep"] == D("17100.00") and not y["rebuilt"]
    y = book_year({**a, "overrides": {"2026-03-31": {"dep": "17500"}}}, *Y, Rates(), "slm")
    assert y["dep"] == D("17500.00") and y["note"] == "depreciation as per books"
    sold = book_year({**a, "disposal_date": "2025-09-30", "sale_value": "120000"}, *Y, Rates(), "slm")
    assert sold["ded"] == D("180000") and sold["close_cost"] == 0 and sold["close_dep"] == 0
    assert sold["dep"] == D("8526.58")  # up to the day before the sale: 182 of 365 days
    assert sold["gain"] == D("120000") - (D("180000") - D("40000") - D("8526.58"))


def test_income_tax_rates_change_from_a_date():
    old = {"id": 1, "name": "Desktop", "cost": "100000", "acquired": "2016-05-01", "cls": "ppe_computers"}
    it = it_blocks([old], date(2017, 4, 1), date(2018, 3, 31), Rates())
    b = it["blocks"][0]
    assert it["rebuilt"] and b["block"] == "computers" and b["rate"] == D("40") and b["open"] == D("40000.00")  # 60% in 2016-17
    r = Rates({"it_rates": [{"block": "computers", "from": "2017-04-01", "rate": "60"}]})
    assert it_blocks([old], date(2017, 4, 1), date(2018, 3, 31), r)["blocks"][0]["dep"] == D("24000.00")


def test_income_tax_half_rate_sale_and_opening():
    a = {"id": 1, "name": "Car", "cost": "800000", "acquired": "2025-11-01", "cls": "ppe_vehicles"}
    b = {"id": 2, "name": "Old car", "cost": "500000", "acquired": "2019-06-01", "cls": "ppe_vehicles",
         "disposal_date": "2025-08-01", "sale_value": "200000"}
    it = it_blocks([a, b], *Y, Rates(), {"from": "2025-04-01", "wdv": {"vehicles": "300000"}})
    v = it["blocks"][0]
    assert not it["rebuilt"] and v["add_half"] == D("800000") and v["ded"] == D("200000")
    assert v["dep_full"] == D("15000.00") and v["dep_half"] == D("60000.00") and v["close"] == D("825000.00")
    gone = it_blocks([b], *Y, Rates(), {"from": "2025-04-01", "wdv": {"vehicles": "300000"}})["blocks"][0]
    assert gone["ceased"] and gone["stcg"] == D("-100000") and gone["dep"] == 0


def _template_with(rows):
    """The template filled in: rows as {heading: value}."""
    wb = openpyxl.load_workbook(io.BytesIO(sources.template()))
    ws = wb["Assets"]
    hdr = [c.value for c in ws[1]]
    for r in rows:
        ws.append([r.get(h) for h in hdr])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_template_round_trip():
    data = _template_with([
        {"Asset": "Dell laptop", "Category": "Computers", "Vendor": "Dell", "Description / bill no": "INV-1", "Put to use": date(2025, 6, 1), "Total cost": 85000},
        {"Asset": "Table", "Category": "Furniture", "Put to use": "31/13/2025", "Total cost": 1000},
        {"Asset": "Old server", "Category": "Computers", "Put to use": "01-04-2021", "Total cost": 300000,
         "Depreciation to date as at": "31-03-2025", "Accumulated depreciation to that date": 250000},
        {"Asset": "Chairs", "Category": "Furnitures & Fixtures", "Put to use": "01-04-2025", "Unit cost": 4500, "Units": 6},
    ])
    rows = sources.read_excel(data)
    assert rows[0]["cls"] == "ppe_computers" and rows[0]["put_to_use"] == "2025-06-01" and rows[0]["bill_no"] == "INV-1" and rows[0]["keep"]
    assert not rows[1]["keep"] and "not a date" in rows[1]["problems"][0]
    assert rows[2]["opening_acc_dep"] == "250000" and rows[2]["opening_as_at"] == "2025-03-31"
    assert rows[3]["cost"] == "27000.00" and rows[3]["units"] == "6" and rows[3]["cls"] == "ppe_furniture"


def test_reads_the_firms_own_register():
    """The firm's layout: Asset Ledger, Descrpition, Category, Put to use, Rate x Units, Total cost, rates as fractions,
    and a Depreciation / WDV pair for every year; past years are kept as in the sheet."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "FAR"
    ws.append([None, "Sl no", "Finacial Year", "Asset Ledger", "Descrpition", "Vendor", "Category", "Put to use", "Rate", "Units",
               "Total cost", "Rate", "Revised Rates", "Depreciation-2023-24", "WDV as on 31/03/2024", "Depreciation-2024-25",
               "WDV as on 31/03/2025", "Depreciation-2025-26", "WDV as on 31/03/2026"])
    ws.append([None, 1, "2023-24", "Laptop", "INV/9", "Dell", "Computers & Laptop", date(2023, 4, 1), 50000, 2, 100000, 0.4, 0.4,
               40000, 60000, 24000, 36000, 14400, 21600])
    ws.append([None, 2, "2024-25", "Glass Doors", "with floor spring", "Makeover", "Furnitures & Fixtures", date(2024, 12, 1), 1000, 3,
               3000, 0.1, 0.1, None, None, 150, 2700, 270, 2430])
    ws.append([None, None, None, None, None, None, None, None, None, 5, 103000])  # totals row
    buf = io.BytesIO()
    wb.save(buf)
    rows = sources.read_excel(buf.getvalue(), before=date(2025, 4, 1))
    assert len(rows) == 2 and all(r["keep"] for r in rows)
    lap, door = rows
    assert (lap["name"], lap["bill_no"], lap["cls"], lap["cost"], lap["units"]) == ("Laptop", "INV/9", "ppe_computers", "100000", "2")
    assert lap["years"] == {"2024-03-31": {"dep": "40000", "wdv": "60000"}, "2025-03-31": {"dep": "24000", "wdv": "36000"}}
    assert door["cls"] == "ppe_furniture" and door["rate_sheet"] == "10.0"
    from app.fa.service import history
    a = {"id": 1, "name": "Laptop", "cls": "ppe_computers", "cost": "100000", "acquired": date(2023, 4, 1), "bill_date": date(2023, 4, 1),
         "overrides": {k: {**v, "src": "sheet"} for k, v in lap["years"].items()}}
    h = history([a], *Y, {"book_method": "it"})["assets"][1]
    assert h["2025-03-31"]["wdv"] == D("36000.00") and h["2026-03-31"]["dep"] == D("14400.00")


# ---- API ---------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def c():
    return TestClient(app)


def _sheet(rows):
    return _template_with(rows)


def test_far_api(c):
    admin, staff = login(c, "admin@sreshta.local"), login(c, "staff@sreshta.local")
    me = c.get("/api/auth/me", headers=admin).json()
    (cl,) = [x for x in me["clients"] if x["name"] == "Horizon Tech Trading LLP"]
    cid, oid = cl["id"], cl["orgs"][0]["id"]
    c.put(f"/api/clients/{cid}/entity", headers=admin, json={"entity_type": "llp"})
    sid = c.post(f"/api/clients/{cid}/fs-sets", headers=admin,
                 json={"org_id": oid, "period_from": "2025-04-01", "period_to": "2026-03-31"}).json()["id"]
    for which, col in (("cur", 2), ("pri", 3)):
        t = c.post(f"/api/fs-sets/{sid}/tb/{which}/upload", headers=admin,
                   files={"file": (f"tb-{which}.xlsx", _tb_file(BOOKS, col), "application/octet-stream")}).json()
        if t["status"] == "pending":
            c.post(f"/api/fs-tbs/{t['id']}/accept", headers=admin)
    c.post(f"/api/fs-sets/{sid}/mappings/accept-suggestions", headers=admin, json={})
    c.put(f"/api/fs-sets/{sid}/mappings", headers=admin, json={"items": [
        {"key": "furniture and fixtures", "sub": "ppe_furniture"}, {"key": "accumulated depreciation", "sub": "ppe_acc_dep"},
        {"key": "depreciation expense", "sub": "dep"}]})
    # books: furniture 1,80,000 -> 2,00,000; accumulated depreciation 40,000 -> 60,000; charge 20,000
    f = c.get(f"/api/orgs/{oid}/far?f=2025-04-01&t=2026-03-31", headers=admin).json()
    assert f["rows"] == [] and {k["id"] for k in f["checks"]} >= {"cost:ppe_furniture:open", "dep"}
    assert c.get(f"/api/orgs/{oid}/far?f=2025-04-01&t=2026-03-31", headers=staff).status_code == 403
    up = c.post(f"/api/orgs/{oid}/far/upload?f=2025-04-01&t=2026-03-31", headers=admin, files={"file": ("far.xlsx", _sheet([
        {"Asset": "Office furniture", "Category": "Furniture & fixtures", "Vendor": "Godrej", "Description / bill no": "G-11",
         "Put to use": "01-04-2020", "Total cost": 180000, "Depreciation to date as at": "31-03-2025", "Accumulated depreciation to that date": 40000},
        {"Asset": "Cabinet", "Category": "Furniture & fixtures", "Vendor": "Ikea", "Description / bill no": "IK-7", "Put to use": "01-10-2025", "Total cost": 20000},
        {"Asset": "Bad row", "Category": "Spaceship", "Put to use": "01-10-2025", "Total cost": 5},
    ]), "application/octet-stream")}).json()
    assert len(up["rows"]) == 3 and not up["rows"][2]["keep"] and up["issues"]
    # nothing in the register until kept
    assert c.get(f"/api/orgs/{oid}/far?f=2025-04-01&t=2026-03-31", headers=admin).json()["rows"] == []
    k = c.post(f"/api/fa-imports/{up['id']}/keep", headers=admin, json={"rows": [{"key": r["key"], "keep": r["keep"]} for r in up["rows"]]})
    assert k.json() == {"kept": 2, "disposed": 0, "replaced": 0}
    f = c.get(f"/api/orgs/{oid}/far?f=2025-04-01&t=2026-03-31", headers=admin).json()
    assert [r["asset_no"] for r in f["rows"]] == ["FA-0001", "FA-0002"]
    assert f["total"]["dep"] == "18047.40"  # 17,100 + 19,000 / 10 x 182 / 365
    ids = {k["id"] for k in f["checks"]}
    assert ids == {"dep", "close_dep:ppe"}  # cost and opening agree; the charge doesn't
    dep = next(k for k in f["checks"] if k["id"] == "dep")
    assert dep["books"] == "20000.00" and dep["actions"] == ["use_books"]  # nothing is ever written to the books
    # the PPE schedule keeps depreciation in total while the register and the books differ
    d = c.get(f"/api/fs-sets/{sid}", headers=admin).json()
    assert "dep_classes" not in d["result"]["ppe"]["ppe"]
    # the user keeps the books' figure: spread over the two assets
    assert c.post(f"/api/orgs/{oid}/far/resolve?f=2025-04-01&t=2026-03-31", headers=admin, json={"check": "dep", "action": "use_books"}).json()["changed"] == 2
    f = c.get(f"/api/orgs/{oid}/far?f=2025-04-01&t=2026-03-31", headers=admin).json()
    assert f["total"]["dep"] == "20000.00" and f["checks"] == []
    assert all(r["as_per_books"] for r in f["rows"])
    d = c.get(f"/api/fs-sets/{sid}", headers=admin).json()
    assert d["result"]["ppe"]["ppe"]["dep_classes"]["ppe_furniture"]["cur"]["close"] == "60000.00"
    x = c.get(f"/api/fs-sets/{sid}/excel", headers=admin)
    texts = [str(v) for row in openpyxl.load_workbook(io.BytesIO(x.content))["PPE Schedule"].iter_rows(values_only=True) for v in row if v]
    assert any("taken from the fixed asset register" in t for t in texts)
    # going back to the register's own figure
    for r in f["rows"]:
        assert c.delete(f"/api/fa-assets/{r['id']}/books/2026-03-31", headers=admin).status_code == 200
    assert c.post(f"/api/orgs/{oid}/far/resolve?f=2025-04-01&t=2026-03-31", headers=admin, json={"check": "dep", "action": "adjust"}).status_code == 400
    # settings: WDV, a rate of its own from a date, Income Tax opening WDV
    st = c.put(f"/api/clients/{cid}/fa-settings", headers=admin, json={
        "book_method": "wdv", "book_rates": [{"cls": "ppe_furniture", "from": "2025-04-01", "rate": "10"}],
        "it_rates": [{"block": "furniture", "from": "2025-04-01", "rate": "10"}],
        "it_opening": {"from": "2025-04-01", "wdv": {"furniture": "100000"}}})
    assert st.status_code == 200, st.text
    f = c.get(f"/api/orgs/{oid}/far?f=2025-04-01&t=2026-03-31", headers=admin).json()
    furn = next(b for b in f["it"]["blocks"] if b["block"] == "furniture")
    assert furn["open"] == "100000.00" and furn["dep"] == "12000.00"  # 10% of 1,20,000: used 182 days, so the full rate
    assert c.put(f"/api/clients/{cid}/fa-settings", headers=admin, json={"book_method": "abc"}).status_code == 400
    x = c.get(f"/api/orgs/{oid}/far/excel?f=2025-04-01&t=2026-03-31", headers=admin)
    wb = openpyxl.load_workbook(io.BytesIO(x.content))
    assert x.status_code == 200 and wb.sheetnames == ["Summary", "FAR", "Movement 2026", "By class", "Income Tax blocks"]
    hdr = [c.value for c in wb["FAR"][4]]
    assert "Depreciation 2020-21" in hdr and "WDV as on 31/03/2026" in hdr and "Cost 2025-26" in hdr
    assert c.get("/api/fa/template", headers=admin).status_code == 200
    # a balancing item for a cost the books have and the register doesn't
    one = f["rows"][1]["id"]
    assert c.delete(f"/api/fa-assets/{one}", headers=admin).status_code == 200
    f = c.get(f"/api/orgs/{oid}/far?f=2025-04-01&t=2026-03-31", headers=admin).json()
    assert any(k["id"] == "cost:ppe_furniture:cur" for k in f["checks"])
    b = c.post(f"/api/orgs/{oid}/far/resolve?f=2025-04-01&t=2026-03-31", headers=admin, json={"check": "cost:ppe_furniture:cur", "action": "balancing_item"})
    assert b.status_code == 200, b.text
    f = c.get(f"/api/orgs/{oid}/far?f=2025-04-01&t=2026-03-31", headers=admin).json()
    assert not any(k["id"].startswith("cost:") for k in f["checks"])


class FakeZoho:
    def get(self, path, **kw):
        if path == "/chartofaccounts/transactions":
            return {"transactions": [
                {"transaction_id": "B1", "transaction_type": "bill", "transaction_date": "2025-06-10", "debit_amount": 120000},
                {"transaction_id": "J1", "transaction_type": "journal", "transaction_date": "2025-09-01", "debit_amount": 5000,
                 "description": "Installation"},
                {"transaction_id": "J2", "transaction_type": "journal", "transaction_date": "2026-01-05", "credit_amount": 40000},
                {"transaction_id": "O1", "transaction_type": "opening_balance", "transaction_date": "2019-04-01", "debit_amount": 70000},
            ], "page_context": {"has_more_page": False}}
        if path == "/bills/B1":
            return {"bill": {"vendor_name": "Dell India", "bill_number": "DL/778", "date": "2025-06-10", "line_items": [
                {"line_item_id": "L1", "account_id": "A9", "name": "Latitude 5440", "description": "SN 1", "item_total": 80000},
                {"line_item_id": "L2", "account_id": "A9", "name": "Latitude 5440", "description": "SN 2", "item_total": 40000},
                {"line_item_id": "L3", "account_id": "EXP", "name": "Carry bag", "item_total": 900}]}}
        if path == "/journals/J1":
            return {"journal": {"journal_date": "2025-09-01", "entry_number": "JV-4", "line_items": [
                {"account_id": "A9", "debit_or_credit": "debit", "amount": 5000, "description": "Installation of server"},
                {"account_id": "BANK", "debit_or_credit": "credit", "amount": 5000}]}}
        raise AssertionError(path)


def test_zoho_pull_reads_document_lines():
    rows, notes = sources.pull_zoho(FakeZoho(), [{"name": "Computers", "zoho_id": "A9", "sub": "ppe_computers"}],
                                    date(2016, 4, 1), date(2026, 3, 31))
    assets = [r for r in rows if r["kind"] == "asset"]
    assert [(r["name"], r["cost"], r["vendor"], r["bill_no"]) for r in assets[:2]] == [
        ("Latitude 5440 SN 1", "80000", "Dell India", "DL/778"), ("Latitude 5440 SN 2", "40000", "Dell India", "DL/778")]
    assert assets[2]["name"] == "Installation of server" and assets[2]["bill_no"] == "JV-4"
    assert "opening balance" in assets[3]["name"]
    (cr,) = [r for r in rows if r["kind"] == "credit"]
    assert cr["cost"] == "40000" and not cr["keep"]
    assert [r["key"] for r in rows] == list(range(len(rows)))
    # only the entries dated in the period asked for, even when Zoho sends the rest
    rows, notes = sources.pull_zoho(FakeZoho(), [{"name": "Computers", "zoho_id": "A9", "sub": "ppe_computers"}],
                                    date(2025, 8, 1), date(2025, 12, 31))
    assert [r["bill_no"] for r in rows] == ["JV-4"] and "3 entries dated outside" in notes[-1]


class FakeZohoDep(FakeZoho):
    def get(self, path, **kw):
        if path == "/chartofaccounts/transactions" and kw.get("account_id") == "AD":
            return {"transactions": [
                {"transaction_id": "J0", "transaction_type": "journal", "transaction_date": "2024-03-31", "credit_amount": 30000},
                {"transaction_id": "J9", "transaction_type": "journal", "transaction_date": "2026-03-31", "credit_amount": 9000},
            ], "page_context": {"has_more_page": False}}
        return super().get(path, **kw)


def test_zoho_pull_from_a_date_brings_the_balance_before_as_an_opening_line():
    """Read from 01-Apr-2025 into an empty register: the 70,000 Zoho held before comes in as one line, with the 30,000
    the depreciation ledger held that day; the year's bill and journal are additions."""
    rows, notes = sources.pull_zoho(FakeZohoDep(), [{"name": "Computers", "zoho_id": "A9", "sub": "ppe_computers"}],
                                    date(2025, 4, 1), date(2026, 3, 31),
                                    acc_dep=[{"name": "Accumulated depreciation", "zoho_id": "AD", "sub": "ppe_acc_dep"}], opening=True)
    op = rows[0]
    assert op["name"] == "Computers: balance at 31-Mar-2025" and op["cost"] == "70000" and op["opening_acc_dep"] == "30000"
    assert op["opening_as_at"] == "2025-03-31" and op["put_to_use"] == "2019-04-01"
    assert [r["bill_no"] for r in rows[1:] if r["kind"] == "asset"] == ["DL/778", "DL/778", "JV-4"]
    # the opening line is depreciated from its WDV of 40,000 (Income Tax, 40%)
    a = {"id": 1, "name": op["name"], "cost": op["cost"], "acquired": date(2019, 4, 1), "cls": "ppe_computers",
         "opening": {"as_at": op["opening_as_at"], "acc_dep": op["opening_acc_dep"]}}
    y = book_year(a, *Y, Rates({}), "it")
    assert y["open_dep"] == D(30000) and y["dep"] == D(16000)


def test_far_on_its_own(c):
    """A year with no financial statements: the register still works; the asset ledgers are picked from the Chart of
    Accounts in the module itself."""
    admin, staff = login(c, "admin@sreshta.local"), login(c, "staff@sreshta.local")
    me = c.get("/api/auth/me", headers=admin).json()
    (cl,) = [x for x in me["clients"] if x["name"] == "Horizon Tech Trading LLP"]
    oid = cl["orgs"][0]["id"]
    q = "?f=2026-04-01&t=2027-03-31"
    f = c.get(f"/api/orgs/{oid}/far{q}", headers=admin).json()
    assert f["scope"]["set_id"] is None and f["books_from"] is None and f["checks"] == []
    assert [r["asset_no"] for r in f["rows"]][:1] == ["FA-0001"]  # the register carries over from last year
    assert c.get(f"/api/orgs/{oid}/far{q}", headers=staff).status_code == 403
    assert c.put(f"/api/orgs/{oid}/far/ledgers{q}", headers=admin, json={"items": [{"key": "made up", "sub": "ppe_plant"}]}).status_code == 400
    a = c.post(f"/api/orgs/{oid}/far/assets{q}", headers=admin, json={"name": "Printer", "cls": "ppe_office", "bill_date": "2026-05-10", "cost": "30000"})
    assert a.status_code == 200, a.text
    f = c.get(f"/api/orgs/{oid}/far{q}", headers=admin).json()
    p = next(r for r in f["rows"] if r["name"] == "Printer")
    assert p["add"] == "30000.00" and Decimal(p["dep"]) > 0
    src = f["sources"]
    assert src["upload"] >= 1 and src["manual"] >= 1
    # taking out everything from one source, after the person confirms it in the app
    assert c.delete(f"/api/orgs/{oid}/far/assets{q}&source=manual", headers=staff).status_code == 403
    assert c.delete(f"/api/orgs/{oid}/far/assets{q}&source=manual", headers=admin).json() == {"deleted": src["manual"]}
    f = c.get(f"/api/orgs/{oid}/far{q}", headers=admin).json()
    assert f["sources"] == {"upload": src["upload"]}
    assert f["zoho_from"] == "2021-04-01"  # the day after the year of the latest asset in the uploaded register (2020-21)
    # a new upload replaces the whole register
    up = c.post(f"/api/orgs/{oid}/far/upload{q}", headers=admin, files={"file": ("far.xlsx", _sheet([
        {"Asset": "HP printer", "Category": "Office equipment", "Put to use": "12-05-2026", "Total cost": 30000},
        {"Asset": "Chair", "Category": "Furniture & fixtures", "Put to use": "12-05-2026", "Total cost": 4000},
    ]), "application/octet-stream")}).json()
    k = c.post(f"/api/fa-imports/{up['id']}/keep", headers=admin, json={"rows": [{"key": r["key"], "keep": r["keep"]} for r in up["rows"]]}).json()
    assert k == {"kept": 2, "disposed": 0, "replaced": src["upload"]}
    f = c.get(f"/api/orgs/{oid}/far{q}", headers=admin).json()
    assert f["sources"] == {"upload": 2} and sorted(r["name"] for r in f["rows"]) == ["Chair", "HP printer"]
    assert f["zoho_from"] == "2027-04-01"


def test_income_tax_only_asset_wise_matches_the_firms_register():
    """The firm's own register: a laptop of 1,10,000 put to use 1-Apr-2015 at 60%, then 40% from 2017-18; a printer of
    27,400 put to use 10-Oct-2025 at 15%, half rate."""
    from app.fa.service import history

    lap = {"id": 1, "name": "Laptop", "cost": "110000", "acquired": date(2015, 4, 1), "bill_date": date(2015, 4, 1), "cls": "ppe_computers"}
    pr = {"id": 2, "name": "Printer", "cost": "27400", "acquired": date(2025, 10, 10), "bill_date": date(2025, 10, 10), "cls": "ppe_office"}
    h = history([lap, pr], *Y, {"book_method": "it"})
    assert h["years"][0]["label"] == "2015-16" and h["years"][-1]["label"] == "2025-26"
    l = h["assets"][1]
    assert [l[k]["dep"] for k in ("2016-03-31", "2017-03-31", "2018-03-31", "2019-03-31", "2020-03-31")] == [
        D("66000.00"), D("26400.00"), D("7040.00"), D("4224.00"), D("2534.40")]
    assert h["rates"][1] == {"first": D("60"), "now": D("40")}
    assert h["assets"][2]["2026-03-31"]["dep"] == D("2055.00") and "2025-03-31" not in h["assets"][2]
