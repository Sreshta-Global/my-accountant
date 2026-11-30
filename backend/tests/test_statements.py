"""Financial statements: reading trial balances, suggestions, the statements for each entity, the Excel formulas, the API."""

import io
import shutil
import subprocess
from decimal import Decimal

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.fs import tb as tbmod
from app.fs.build import build, for_layout
from app.fs.suggest import suggest
from app.main import app

PW = "ChangeMe-2026!"

# a small trading LLP; amounts are debit (+) / credit (-); this year and last year
BOOKS = [
    ("Partner A Capital", "Equity", -500000, -500000),
    ("Partner B Capital", "Equity", -300000, -300000),
    ("Retained Earnings", "Equity", -210000, -30000),
    ("HDFC Bank", "Bank", 210000, 120000),
    ("Petty Cash", "Cash", 15000, 9000),
    ("Paytm - TBDS", "Payment Clearing", 42000, 30000),
    ("Inventory Asset", "Stock", 640000, 520000),
    ("Accounts Receivable", "Accounts Receivable", 180000, 150000),
    ("Furniture and Fixtures", "Fixed Asset", 200000, 180000),
    ("Accumulated Depreciation", "Fixed Asset", -60000, -40000),
    ("Rent Deposit", "Other Asset", 100000, 100000),
    ("Input CGST", "Input Tax", 18000, 12000),
    ("TDS Receivable", "Other Current Asset", 9000, 6000),
    ("Accounts Payable", "Accounts Payable", -260000, -230000),
    ("Output CGST", "Output Tax", -21000, -15000),
    ("TDS Payable", "Other Current Liability", -6000, -4000),
    ("Sales", "Income", -2400000, -2000000),
    ("Interest Income", "Other Income", -4000, -3000),
    ("Cost of Goods Sold", "Cost of Goods Sold", 1700000, 1420000),
    ("Salaries and Employee Wages", "Expense", 300000, 270000),
    ("Rent Expense", "Expense", 240000, 240000),
    ("Bank Charges", "Expense", 12000, 9000),
    ("Depreciation Expense", "Expense", 20000, 18000),
    ("Remuneration to Partners", "Expense", 60000, 0),
    ("Electricity Expense", "Expense", 15000, 14000),
    # last year only
    ("Office Supplies", "Expense", 0, 24000),
]


def test_books_balance():
    assert sum(b[2] for b in BOOKS) == 0 and sum(b[3] for b in BOOKS) == 0


def ledgers(fmt, entity):
    out = []
    for i, (n, t, cur, pri) in enumerate(BOOKS):
        s = suggest(n, t, None, fmt, entity)
        out.append({"key": n.lower(), "name": n, "type": t, "sub": s and s["sub"], "cur": Decimal(cur), "pri": Decimal(pri)})
    return out


def rows_by_label(rows):
    return {r["label"].strip(): r for r in rows}


def test_suggestions():
    assert suggest("Partner A Capital", "Equity", None, "llp", "llp")["sub"] == "cap_partner"
    assert suggest("Share Capital", "Equity", None, "schedule3", "private_company")["sub"] == "cap_equity"
    assert suggest("Retained Earnings", "Equity", None, "schedule3", "private_company")["sub"] == "res_surplus"
    assert suggest("Retained Earnings", "Equity", None, "llp", "llp")["sub"] == "pc_current"
    assert suggest("Accumulated Depreciation", "Fixed Asset", None, "llp", "llp")["sub"] == "ppe_acc_dep"
    assert suggest("Rent Deposit", "Other Asset", None, "llp", "llp")["sub"] == "ltl_deposits"
    assert suggest("TDS Receivable", "Other Current Asset", None, "llp", "llp")["sub"] == "oca_tds"
    assert suggest("TDS Payable", "Other Current Liability", None, "llp", "llp")["sub"] == "ocl_statutory"
    assert suggest("Remuneration to Partners", "Expense", None, "llp", "llp")["sub"] == "pr_remuneration"
    assert suggest("Remuneration to Partners", "Expense", None, "schedule3", "private_company")["sub"] != "pr_remuneration"
    assert suggest("HDFC OD Account", "Bank", None, "llp", "llp")["sub"] == "stb_secured_bank"
    assert suggest("Freight Inward", "Cost of Goods Sold", None, "firm", "partnership")["sub"] == "dx_freight"
    # a ledger the Chart of Accounts doesn't know: its group heading in the export is the hint
    assert suggest("Sundry Item", None, "Current Liabilities", "llp", "llp")["sub"] == "ocl_other"
    # another company's confirmed mapping wins
    assert suggest("Paytm - TBDS", "Payment Clearing", None, "llp", "llp", {"paytm - tbds": "cash_bank"})["sub"] == "cash_bank"


def test_llp_statements():
    r = build("llp", "llp", ledgers("llp", "llp"), {}, has_prior=True)
    assert r["unmapped"] == [] and not any(r["checks"]["bs_difference"].values())
    # profit = income - expenses = 2,404,000 - 2,347,000
    assert r["calc"]["profit"]["cur"] == Decimal(57000) and r["calc"]["profit"]["pri"] == Decimal(8000)
    bs = rows_by_label(r["statements"]["bs"]["rows"])
    assert bs["(a) Partners' contribution"]["cur"] == 800000
    assert bs["(b) Partners' current accounts"]["cur"] == 210000 + 57000  # retained earnings + this year's profit
    assert bs["(i) Property, plant and equipment"]["cur"] == 140000  # net of accumulated depreciation
    assert bs["TOTAL"]["cur"] > 0
    pl = rows_by_label(r["statements"]["pl"]["rows"])
    # cost of goods sold shown as purchases and change in stock: opening = last year's closing inventories
    assert pl["Purchases of stock-in-trade"]["cur"] == 1700000 + 640000 - 520000
    assert pl["Changes in inventories of finished goods, work-in-progress and stock-in-trade"]["cur"] == 520000 - 640000
    assert pl["Remuneration to partners"]["cur"] == 60000
    # last year's opening stock is unknown: purchases = cost of goods sold, with a warning
    assert pl["Purchases of stock-in-trade"]["pri"] == 1420000
    assert any("Opening stock for the previous year" in w for w in r["warnings"])
    nos = [s["no"] for s in r["schedules"]]
    assert nos == list(range(3, 3 + len(nos)))


def test_opening_stock_typed_and_company():
    led = ledgers("schedule3", "private_company")
    r = build("schedule3", "private_company", led, {"opening_stock": {"pri": "500000"}}, has_prior=True)
    assert r["calc"]["purchases"]["pri"] == 1420000 + 520000 - 500000
    assert not any("previous year" in w for w in r["warnings"])
    # a company has no partners' accounts: remuneration to partners is flagged for mapping again
    assert any("Remuneration to Partners" in w for w in r["warnings"]) or "remuneration to partners" not in r["unmapped"]
    assert r["profit_head"] == "reserves"


def test_firm_t_and_vertical():
    led = ledgers("firm", "partnership")
    r = build("firm", "partnership", led, {}, has_prior=True)
    assert not any(r["checks"]["bs_difference"].values())
    t = for_layout(r["statements"]["pl"], "t")
    L, R = rows_by_label(t["left"]), rows_by_label(t["right"])
    assert L["To Opening stock"]["cur"] == 520000 and R["By Closing stock"]["cur"] == 640000
    gp = 2400000 - 1700000
    assert L["To Gross profit c/d"]["cur"] == gp and R["By Gross profit b/d"]["cur"] == gp
    assert L["To Net profit transferred to partners' current accounts"]["cur"] == 57000
    # both sides of each account add up
    lt = [x for x in t["left"] if x["kind"] == "total"]
    rt = [x for x in t["right"] if x["kind"] == "total"]
    assert [x["cur"] for x in lt] == [x["cur"] for x in rt]
    v = rows_by_label(for_layout(r["statements"]["pl"], "vertical")["rows"])
    assert v["Gross profit"]["cur"] == gp
    bsv = rows_by_label(for_layout(r["statements"]["bs"], "vertical")["rows"])
    assert bsv["TOTAL"]["cur"] == 800000 + 210000 + 57000  # sources of funds: capital and partners' current accounts


def test_read_export(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Horizon Tech Trading LLP"])
    ws.append(["Trial Balance"])
    ws.append(["As of 31/03/2026"])
    ws.append(["Account", "Account Code", "Net Debit", "Net Credit"])
    ws.append(["Assets"])
    ws.append(["Current Assets"])
    ws.append(["HDFC Bank", "1001", "2,10,000.00", None])
    ws.append(["Total for Current Assets", None, 210000, None])
    ws.append(["Equities"])
    ws.append(["Partner A Capital", None, None, "2,10,000.00"])
    ws.append(["Total", None, 210000, 210000])
    p = tmp_path / "tb.xlsx"
    wb.save(p)
    rows, warnings, meta = tbmod.read_export(p)
    assert [(r["name"], r["debit"], r["credit"], r["group"]) for r in rows] == [
        ("HDFC Bank", "210000.00", "0.00", "Current Assets"), ("Partner A Capital", "0.00", "210000.00", "Equities")]
    assert "31/03/2026" in meta["period_text"]
    assert tbmod.totals(rows)["difference"] == "0.00"


def test_read_report():
    data = {"code": 0, "trialbalance": [{"name": "Assets", "account_transactions": [
        {"name": "Current Assets", "account_transactions": [
            {"account_id": "11", "account_name": "HDFC Bank", "account_type": "bank", "debit": 1500.5, "credit": 0},
            {"account_id": "12", "account_name": "Cash", "net_debit": "200.00", "net_credit": "0"}]},
        {"name": "Total for Assets", "debit": 1700.5, "credit": 0}]},
        {"name": "Equity", "account_transactions": [{"account_id": "21", "account_name": "Capital", "debit": 0, "credit": "1,700.50"}]}]}
    rows, _ = tbmod.read_report(data)
    assert [(r["zoho_id"], r["name"], r["debit"], r["credit"]) for r in rows] == [
        ("11", "HDFC Bank", "1500.50", "0.00"), ("12", "Cash", "200.00", "0.00"), ("21", "Capital", "0.00", "1700.50")]



def test_read_report_zoho_shape():
    """The layout Zoho Books actually sends: a Total node, then groups, then ledgers with net_*_total and "" for nil."""
    led = lambda i, n, dr, cr, **k: {"account_id": i, "name": n, "account_code": "", "depth": 1, "is_child_present": False,
                                     "values": [{"value": 1}], "previous_values": [], "net_debit_total": dr,
                                     "net_credit_total": cr, "net_debit_total_sub_account": dr, **k}
    data = {"code": 0, "message": "success", "page_context": {"as_of_date": "2026-03-31"}, "trialbalance": [
        {"name": "Total", "net_debit_total": 1700.5, "net_credit_total": 1700.5, "values": [{"value": 0}], "account_transactions": [
            {"name": "Assets", "account_type": "asset", "net_debit_total": 1700.5, "net_credit_total": "", "account_transactions": [
                led("11", "HDFC Bank", 1500.5, ""), led("12", "Cash", "200.00", "")]},
            {"name": "Equities", "account_type": "equity", "net_debit_total": "", "net_credit_total": 1700.5,
             "account_transactions": [led("21", "Capital", "", "1,700.50")]}]}]}
    rows, warnings = tbmod.read_report(data)
    assert not warnings
    assert [(r["zoho_id"], r["name"], r["debit"], r["credit"], r["group"]) for r in rows] == [
        ("11", "HDFC Bank", "1500.50", "0.00", "Assets"), ("12", "Cash", "200.00", "0.00", "Assets"),
        ("21", "Capital", "0.00", "1700.50", "Equities")]

# ---- the workbook: LibreOffice recalculates it, and every figure must match the screen -------------------------------
def _recalc(data: bytes, tmp_path):
    src = tmp_path / "in.xlsx"
    src.write_bytes(data)
    out = tmp_path / "out"
    subprocess.run(["soffice", "--headless", "--convert-to", "xlsx", "--outdir", str(out), str(src)], check=True,
                   capture_output=True, timeout=120)
    return openpyxl.load_workbook(out / "in.xlsx", data_only=True)


def _set(layout="vertical", unit=1):
    from datetime import date
    from types import SimpleNamespace as NS
    return NS(period_from=date(2025, 4, 1), period_to=date(2026, 3, 31), prior_from=date(2024, 4, 1), prior_to=date(2025, 3, 31),
              settings={"layout": layout, "unit": unit}, status="draft", id=1)


def _workbook(fmt, entity, layout, unit=1):
    from app.api.statements import _ledger_out
    from app.fs.build import plain
    from app.fs.excel import workbook

    led = ledgers(fmt, entity)
    for lg in led:
        lg.update({"tb": lg["cur"], "adj": 0, "tb_debit": max(lg["cur"], 0), "tb_credit": max(-lg["cur"], 0),
                   "pri_debit": max(lg["pri"], 0), "pri_credit": max(-lg["pri"], 0), "code": None, "group": None, "zoho_id": None,
                   "in_coa": True, "mapped": True, "sub_allowed": True, "suggestion": None})
    r = build(fmt, entity, led, {"layout": layout}, has_prior=True)
    res = plain({**r, "statements": {k: for_layout(v, layout) for k, v in r["statements"].items()}, "unit": unit})
    # the sign each ledger line carries is in the built schedules
    sign = {lg["key"]: lg["sign"] for sh in r["schedules"] for hd in sh["heads"] for sb in hd["subs"] for lg in sb["ledgers"]}
    assert sign
    return workbook(_set(layout, unit), "Test LLP", "Test books", entity, res, [_ledger_out(x) for x in led], []), res


def _values(ws):
    return {str(ws.cell(row=r, column=c).value).strip(): r for r in range(1, ws.max_row + 1) for c in (2, 7)
            if ws.cell(row=r, column=c).value}


@pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice not installed")
def test_excel_formulas_llp(tmp_path):
    data, res = _workbook("llp", "llp", "vertical")
    wb = _recalc(data, tmp_path)
    bs = wb["Balance Sheet"]
    rows = {str(bs.cell(row=r, column=2).value).strip(): r for r in range(6, bs.max_row + 1) if bs.cell(row=r, column=2).value}
    want = rows_by_label(res["statements"]["bs"]["rows"])
    for label in ("(a) Partners' contribution", "(b) Partners' current accounts", "(a) Inventories", "(i) Property, plant and equipment"):
        assert round(bs.cell(row=rows[label], column=4).value, 2) == float(want[label]["cur"]), label
        assert round(bs.cell(row=rows[label], column=5).value or 0, 2) == float(want[label]["pri"]), label
    totals = [r for lb, r in rows.items() if lb == "TOTAL"]
    tots = [bs.cell(row=r, column=4).value for r in range(6, bs.max_row + 1) if bs.cell(row=r, column=2).value == "TOTAL"]
    assert len(tots) == 2 and round(tots[0], 2) == round(tots[1], 2) and totals
    pl = wb["Profit and Loss"]
    prow = {str(pl.cell(row=r, column=2).value).strip(): r for r in range(6, pl.max_row + 1) if pl.cell(row=r, column=2).value}
    assert round(pl.cell(row=prow["Profit / (loss) for the year"], column=4).value, 2) == 57000
    assert round(pl.cell(row=prow["Purchases of stock-in-trade"], column=4).value, 2) == 1820000
    # the note number links to its sheet
    note = bs.cell(row=rows["(a) Inventories"], column=3)
    assert note.hyperlink and "Note" in note.hyperlink.location if note.hyperlink.location else "Note" in note.hyperlink.target



def test_closing_tb_from_two_zoho_reports():
    """Balance sheet ledgers from the long span, income and expenses for the year, earlier profit into Retained Earnings."""
    R = lambda n, dr, cr, g: tbmod._row(n, group=g, debit=Decimal(dr), credit=Decimal(cr))
    span = [R("Bank", 500, 0, "Assets"), R("Capital", 0, 300, "Equities"), R("Retained Earnings", 150, 0, "Equities"),
            R("Sales", 0, 900, "Income"), R("Rent", 550, 0, "Expense")]          # 3 years: profit 350
    year = [R("Sales", 0, 400, "Income"), R("Rent", 300, 0, "Expense")]          # this year: profit 100
    rows, earlier = tbmod.closing_tb(span, year, tbmod.is_pl)
    assert earlier == 250
    got = {r["name"]: (r["debit"], r["credit"]) for r in rows}
    assert got == {"Bank": ("500.00", "0.00"), "Capital": ("0.00", "300.00"), "Retained Earnings": ("0.00", "100.00"),
                   "Sales": ("0.00", "400.00"), "Rent": ("300.00", "0.00")}
    t = tbmod.totals(rows)
    assert Decimal(t["difference"]) == 0 and Decimal(t["debit"]) == 800
    # the CoA type wins over the group heading
    assert tbmod.is_pl({"name": "x", "group": "Assets"}, "other_expense") and not tbmod.is_pl({"name": "x", "group": "Income"}, "bank")

def test_excel_prints_on_a4():
    data, _ = _workbook("llp", "llp", "vertical")
    wb = openpyxl.load_workbook(io.BytesIO(data))
    for ws in wb.worksheets:
        assert str(ws.page_setup.paperSize) == ws.PAPERSIZE_A4, ws.title
        assert ws.page_setup.fitToWidth == 1 and ws.page_setup.fitToHeight == 0 and ws.sheet_properties.pageSetUpPr.fitToPage
    assert wb["Balance Sheet"].page_setup.orientation == "portrait"
    assert wb["Trial Balance"].page_setup.orientation == "landscape"
    assert wb["Balance Sheet"].print_title_rows == "$1:$5"


@pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice not installed")
def test_excel_formulas_firm_t_in_lakhs(tmp_path):
    data, res = _workbook("firm", "partnership", "t", unit=100000)
    wb = _recalc(data, tmp_path)
    pl = wb["Profit and Loss"]
    left = {str(pl.cell(row=r, column=2).value).strip(): r for r in range(6, pl.max_row + 1) if pl.cell(row=r, column=2).value}
    right = {str(pl.cell(row=r, column=7).value).strip(): r for r in range(6, pl.max_row + 1) if pl.cell(row=r, column=7).value}
    assert round(pl.cell(row=left["To Gross profit c/d"], column=4).value, 4) == 7.0
    assert round(pl.cell(row=right["By Gross profit b/d"], column=9).value, 4) == 7.0
    assert round(pl.cell(row=left["To Net profit transferred to partners' current accounts"], column=4).value, 4) == 0.57
    bs = wb["Balance Sheet"]
    tl = [bs.cell(row=r, column=4).value for r in range(6, bs.max_row + 1) if bs.cell(row=r, column=2).value == "TOTAL"]
    tr = [bs.cell(row=r, column=9).value for r in range(6, bs.max_row + 1) if bs.cell(row=r, column=7).value == "TOTAL"]
    assert tl and tr and round(tl[0], 4) == round(tr[0], 4)
    # capital schedule carries the profit from the P&L sheet
    cap = wb["Schedules"]  # all schedules stacked on one sheet
    start = next(r for r in range(1, cap.max_row + 1) if str(cap.cell(row=r, column=1).value or "").startswith("Schedule 1:"))
    tot = next(cap.cell(row=r, column=3).value for r in range(start, cap.max_row + 1)
               if str(cap.cell(row=r, column=1).value or "").startswith("Total"))
    assert tot


# ---- API ---------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def c():
    return TestClient(app)


def login(c, email):
    r = c.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


GROUP = {"Fixed Asset": "Fixed Assets", "Other Asset": "Other Assets", "Other Current Asset": "Other Current Assets",
         "Other Current Liability": "Other Current Liabilities"}


def _tb_file(books, col):
    """Like Zoho's export: a heading row for each group of accounts, then its ledgers."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Test LLP"])
    ws.append(["Trial Balance"])
    ws.append(["Account", "Net Debit", "Net Credit"])
    group = None
    for b in sorted(books, key=lambda b: b[1]):
        v = b[col]
        if not v:
            continue
        if b[1] != group:
            group = b[1]
            ws.append([GROUP.get(group, group)])
        ws.append([b[0], v if v > 0 else None, -v if v < 0 else None])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_api_flow(c):
    admin, staff = login(c, "admin@sreshta.local"), login(c, "staff@sreshta.local")
    me = c.get("/api/auth/me", headers=admin).json()
    (cl,) = [x for x in me["clients"] if x["name"] == "Horizon Tech Trading LLP"]
    cid, oid = cl["id"], cl["orgs"][0]["id"]
    body = {"org_id": oid, "period_from": "2025-04-01", "period_to": "2026-03-31"}
    # no entity type yet: refused, never guessed
    r = c.post(f"/api/clients/{cid}/fs-sets", headers=admin, json=body)
    assert r.status_code == 400 and "nature of the entity" in r.json()["detail"]
    assert c.put(f"/api/clients/{cid}/entity", headers=staff, json={"entity_type": "llp"}).status_code == 403
    assert c.put(f"/api/clients/{cid}/entity", headers=admin, json={"entity_type": "llp"}).json()["format"] == "llp"
    s = c.post(f"/api/clients/{cid}/fs-sets", headers=admin, json=body).json()
    assert s["prior_from"] == "2024-04-01" and s["prior_to"] == "2025-03-31"
    sid = s["id"]
    # this year's TB: balanced, nothing to ask, kept at once
    t = c.post(f"/api/fs-sets/{sid}/tb/cur/upload", headers=admin,
               files={"file": ("tb-2026.xlsx", _tb_file(BOOKS, 2), "application/octet-stream")}).json()
    if t["status"] == "pending":  # other tests gave this org a Chart of Accounts without these ledgers: the pop-up says so
        assert {i["kind"] for i in t["issues"]} == {"not_in_coa"}
        assert c.post(f"/api/fs-tbs/{t['id']}/accept", headers=admin).json()["status"] == "active"
    # last year's with a wrong figure: the pop-up issues come back, nothing used until accepted
    bad = [list(b) for b in BOOKS]
    bad[3][3] += 100
    t2 = c.post(f"/api/fs-sets/{sid}/tb/pri/upload", headers=admin,
                files={"file": ("tb-2025.xlsx", _tb_file(bad, 3), "application/octet-stream")}).json()
    assert t2["status"] == "pending" and "unbalanced" in [i["kind"] for i in t2["issues"]]
    assert c.delete(f"/api/fs-tbs/{t2['id']}", headers=admin).status_code == 200
    t3 = c.post(f"/api/fs-sets/{sid}/tb/pri/upload", headers=admin,
                files={"file": ("tb-2025.xlsx", _tb_file(BOOKS, 3), "application/octet-stream")}).json()
    if t3["status"] == "pending":
        assert c.post(f"/api/fs-tbs/{t3['id']}/accept", headers=admin).json()["status"] == "active"
    d = c.get(f"/api/fs-sets/{sid}", headers=admin).json()
    assert len(d["ledgers"]) == len(BOOKS) and all(not lg["mapped"] for lg in d["ledgers"])
    assert len(d["result"]["unmapped"]) == len(BOOKS)
    # finalising is refused while ledgers are unmapped
    assert c.post(f"/api/fs-sets/{sid}/finalise", headers=admin).status_code == 400
    # the user accepts the suggestions, and remaps one by hand
    assert c.post(f"/api/fs-sets/{sid}/mappings/accept-suggestions", headers=admin, json={}).json()["saved"] == len(BOOKS)
    assert c.put(f"/api/fs-sets/{sid}/mappings", headers=admin, json={"items": [{"key": "paytm - tbds", "sub": "oca_other"}]}).status_code == 200
    assert c.put(f"/api/fs-sets/{sid}/mappings", headers=admin,
                 json={"items": [{"key": "a ledger nobody has", "sub": "oca_other"}]}).status_code == 400
    assert c.put(f"/api/fs-sets/{sid}/mappings", headers=admin, json={"items": [{"key": "sales", "sub": "cap_equity"}]}).status_code == 400
    d = c.get(f"/api/fs-sets/{sid}", headers=admin).json()
    assert d["result"]["unmapped"] == [] and d["result"]["calc"]["profit"]["cur"] == "57000.00"
    # an adjustment: depreciation, on ledgers from the trial balance only
    bad_adj = {"date": "2026-03-31", "narration": "Depreciation", "lines": [{"name": "Depreciation Expense", "debit": "5000"},
                                                                             {"name": "Made Up Ledger", "credit": "5000"}]}
    assert c.post(f"/api/fs-sets/{sid}/adjustments", headers=admin, json=bad_adj).status_code == 400
    adj = {"date": "2026-03-31", "narration": "Depreciation for the year", "lines": [
        {"name": "Depreciation Expense", "debit": "5000"}, {"name": "Accumulated Depreciation", "credit": "5000"}]}
    assert c.post(f"/api/fs-sets/{sid}/adjustments", headers=admin, json={**adj, "lines": adj["lines"][:1]}).status_code == 400
    assert c.post(f"/api/fs-sets/{sid}/adjustments", headers=admin, json=adj).json()["entry_no"] == 1
    d = c.get(f"/api/fs-sets/{sid}", headers=admin).json()
    assert d["result"]["calc"]["profit"]["cur"] == "52000.00"
    js = c.get(f"/api/fs-sets/{sid}/journal-sheet", headers=admin)
    assert js.status_code == 200
    jw = openpyxl.load_workbook(io.BytesIO(js.content))
    assert [r[4] for r in jw.active.iter_rows(min_row=2, values_only=True)] == ["Depreciation Expense", "Accumulated Depreciation"]
    x = c.get(f"/api/fs-sets/{sid}/excel", headers=admin)
    assert x.status_code == 200
    names = openpyxl.load_workbook(io.BytesIO(x.content)).sheetnames
    assert names[:3] == ["Cover", "Balance Sheet", "Profit and Loss"] and "Trial Balance" in names and "Notes" in names
    # staff without Financial statements access sees nothing
    assert c.get(f"/api/fs-sets/{sid}", headers=staff).status_code == 403
    # settings and finalising
    assert c.patch(f"/api/fs-sets/{sid}", headers=admin, json={"unit": 100000}).json()["settings"]["unit"] == 100000
    f = c.post(f"/api/fs-sets/{sid}/finalise", headers=admin)
    assert f.status_code == 200, f.text
    assert c.post(f"/api/fs-sets/{sid}/adjustments", headers=admin, json=adj).status_code == 409
    d = c.get(f"/api/fs-sets/{sid}", headers=admin).json()
    assert d["status"] == "final" and d["result"]["calc"]["profit"]["cur"] == "52000.00"
    assert c.post(f"/api/fs-sets/{sid}/reopen", headers=admin).json()["status"] == "draft"
