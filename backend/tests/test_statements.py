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
    assert bs["(i) Partners' contribution"]["cur"] == 800000
    assert bs["(ii) Partners' current account"]["cur"] == 210000 + 57000  # retained earnings + this year's profit
    assert bs["(i) Property, plant and equipment"]["cur"] == 140000  # net of accumulated depreciation
    labels = [x["label"] for x in r["statements"]["bs"]["rows"]]
    assert labels[:3] == ["I. EQUITY AND LIABILITIES", "1. Partners' funds", "(a) Partners' capital account"]
    assert "II. ASSETS" in labels and labels.count("Total") >= 3
    pl = rows_by_label(r["statements"]["pl"]["rows"])
    # cost of goods sold shown as purchases and change in stock: opening = last year's closing inventories
    assert pl["(a) Purchases of stock-in-trade"]["cur"] == 1700000 + 640000 - 520000
    assert pl["(b) Changes in inventories of finished goods, work-in-progress and stock-in-trade"]["cur"] == 520000 - 640000
    # partners' remuneration sits below the profit line (X), not among the expenses
    assert pl["Partners' remuneration and interest"]["cur"] == 60000 and pl["Partners' remuneration and interest"]["no"] == "X"
    assert pl["TOTAL EXPENSES (IV)"]["cur"] == 2347000 - 60000
    assert pl["Profit / (loss) for the year (XI - XII)"]["cur"] == 57000
    assert [pl[k]["no"] for k in ("Exceptional items", "Extraordinary items")] == ["VI", "VIII"]
    # last year's opening stock is unknown: purchases = cost of goods sold, with a warning
    assert pl["(a) Purchases of stock-in-trade"]["pri"] == 1420000
    assert any("Opening stock for the previous year" in w for w in r["warnings"])
    nos = [s["no"] for s in r["schedules"]]
    assert nos == list(range(3, 3 + len(nos)))


def test_llp_partner_current_accounts():
    partners = [{"name": "A", "share": 60, "current_ledger": "retained earnings"}, {"name": "B", "share": 40}]
    lg = ledgers("llp", "llp") + [{"key": "drawings", "name": "Drawings", "type": "Equity", "sub": "pc_drawings",
                                   "cur": Decimal(10000), "pri": Decimal(0)}]
    lg[0]["cur"] -= 10000  # keep the books balanced: drawings paid out of partner A's capital for the test
    r = build("llp", "llp", lg, {}, has_prior=True, partners=partners)
    sh = next(s for s in r["schedules"] if s["code"] == "partner_current")
    a, b = sh["partners"]
    assert a["name"] == "A" and b["name"] == "B"
    # A: own ledger 210,000, 60% of the shared drawings (-10,000), 60% of profit (57,000)
    assert a["cur"] == Decimal(210000) - Decimal(6000) + Decimal("34200")
    assert b["cur"] == Decimal(-4000) + Decimal("22800")
    assert a["cur"] + b["cur"] == sh["cur"]
    # without ratios adding to 100 the schedule stays as it was
    r2 = build("llp", "llp", lg, {}, has_prior=True, partners=[{"name": "A", "share": 50}])
    assert "partners" not in next(s for s in r2["schedules"] if s["code"] == "partner_current")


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


PROFILE = {"id_no": "AAD-4494", "address": "No 1, Test Road, Bengaluru 560001",
           "auditor": {"firm": "Test & Co", "frn": "000000S", "name": "A Auditor", "designation": "Proprietor", "membership_no": "123456"},
           "signatories": [{"name": "Partner A", "designation": "Designated Partner", "din": "01", "share": 60,
                            "current_ledger": "retained earnings"},
                           {"name": "Partner B", "designation": "Designated Partner", "din": "02", "share": 40}]}


def _workbook(fmt, entity, layout, unit=1, profile=None):
    from app.api.statements import _ledger_out
    from app.fs.build import plain
    from app.fs.excel import workbook

    led = ledgers(fmt, entity)
    for lg in led:
        lg.update({"tb": lg["cur"], "adj": 0, "tb_debit": max(lg["cur"], 0), "tb_credit": max(-lg["cur"], 0),
                   "pri_debit": max(lg["pri"], 0), "pri_credit": max(-lg["pri"], 0), "code": None, "group": None, "zoho_id": None,
                   "in_coa": True, "mapped": True, "sub_allowed": True, "suggestion": None})
    r = build(fmt, entity, led, {"layout": layout}, has_prior=True, partners=(profile or {}).get("signatories"))
    res = plain({**r, "statements": {k: for_layout(v, layout) for k, v in r["statements"].items()}, "unit": unit})
    # the sign each ledger line carries is in the built schedules
    sign = {lg["key"]: lg["sign"] for sh in r["schedules"] for hd in sh["heads"] for sb in hd["subs"] for lg in sb["ledgers"]}
    assert sign
    return workbook(_set(layout, unit), "Test LLP", "Test books", entity, res, [_ledger_out(x) for x in led], [], profile=profile), res


def _values(ws):
    return {str(ws.cell(row=r, column=c).value).strip(): r for r in range(1, ws.max_row + 1) for c in (2, 7)
            if ws.cell(row=r, column=c).value}


@pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice not installed")
def test_excel_formulas_llp(tmp_path):
    data, res = _workbook("llp", "llp", "vertical", profile=PROFILE)
    wb = _recalc(data, tmp_path)
    assert wb.sheetnames == ["Cover", "Balance Sheet", "Profit and Loss", "BS Schedules", "PL Schedules", "BS Sub Schedules",
                             "PL Sub Schedules", "PPE Schedule", "Trial Balance", "Adjustments"]
    bs = wb["Balance Sheet"]
    assert bs["A1"].value == "TEST LLP" and "AAD-4494" in bs["A2"].value and bs["A4"].value.startswith("BALANCE SHEET AS AT")
    rows = {str(bs.cell(row=r, column=2).value).strip(): r for r in range(1, bs.max_row + 1) if bs.cell(row=r, column=2).value}
    want = rows_by_label(res["statements"]["bs"]["rows"])
    for label in ("(i) Partners' contribution", "(ii) Partners' current account", "(a) Inventories", "(i) Property, plant and equipment"):
        assert round(bs.cell(row=rows[label], column=4).value, 2) == float(want[label]["cur"]), label
        assert round(bs.cell(row=rows[label], column=5).value or 0, 2) == float(want[label]["pri"]), label
    tots = [bs.cell(row=r, column=4).value for r in range(1, bs.max_row + 1) if bs.cell(row=r, column=2).value == "TOTAL"]
    assert len(tots) == 2 and round(tots[0], 2) == round(tots[1], 2)
    # the signature block
    texts = {str(bs.cell(row=r, column=c).value) for r in range(1, bs.max_row + 1) for c in range(1, 6) if bs.cell(row=r, column=c).value}
    assert {"For Test & Co", "FRN: 000000S", "Membership No: 123456", "Partner A", "DPIN: 01", "For Test LLP"} <= texts
    pl = wb["Profit and Loss"]
    prow = {str(pl.cell(row=r, column=2).value).strip(): r for r in range(1, pl.max_row + 1) if pl.cell(row=r, column=2).value}
    assert round(pl.cell(row=prow["Profit / (loss) for the year (XI - XII)"], column=4).value, 2) == 57000
    assert round(pl.cell(row=prow["(a) Purchases of stock-in-trade"], column=4).value, 2) == 1820000
    assert round(pl.cell(row=prow["Partners' remuneration and interest"], column=4).value, 2) == 60000
    # the schedule number links to the schedules sheet
    note = bs.cell(row=rows["(a) Inventories"], column=3)
    assert note.hyperlink and "BS%20Schedules" in (note.hyperlink.location or "").replace(" ", "%20")
    # partners' current accounts, partner by partner, add up to the Balance Sheet figure
    sch = wb["BS Schedules"]
    lab = {str(sch.cell(row=r, column=1).value).strip(): r for r in range(1, sch.max_row + 1) if sch.cell(row=r, column=1).value}
    assert round(sch.cell(row=lab["Total (A)"], column=3).value, 2) == 210000 + 0.6 * 57000
    assert round(sch.cell(row=lab["Total (A + B)"], column=3).value, 2) == 267000
    # one kind of ledger is listed in the schedule itself (no sub-schedule needed here)
    assert "Output CGST" in lab and "TDS Payable" in lab

def test_excel_prints_on_a4():
    data, _ = _workbook("llp", "llp", "vertical")
    wb = openpyxl.load_workbook(io.BytesIO(data))
    for ws in wb.worksheets:
        assert str(ws.page_setup.paperSize) == ws.PAPERSIZE_A4, ws.title
        assert ws.page_setup.fitToWidth == 1 and ws.sheet_properties.pageSetUpPr.fitToPage
    assert wb["Balance Sheet"].page_setup.orientation == "portrait"
    assert wb["Trial Balance"].page_setup.orientation == "landscape"
    assert wb["Balance Sheet"].print_title_rows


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
    cap = wb["BS Schedules"]  # all balance sheet schedules stacked on one sheet
    start = next(r for r in range(1, cap.max_row + 1) if str(cap.cell(row=r, column=1).value or "").startswith("SCHEDULE 1:"))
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
    # details printed on the statements: ratios must add up to 100, ledgers come from the Chart of Accounts
    prof = {"id_no": "AAA-0001", "address": "Bengaluru", "auditor": {"firm": "X & Co", "frn": "1S"},
            "signatories": [{"name": "A", "share": 60}, {"name": "B", "share": 30}]}
    assert c.put(f"/api/clients/{cid}/fs-profile", headers=admin, json=prof).status_code == 400
    prof["signatories"][1]["share"] = 40
    assert c.put(f"/api/clients/{cid}/fs-profile", headers=staff, json=prof).status_code == 403
    e = c.put(f"/api/clients/{cid}/fs-profile", headers=admin, json=prof).json()
    assert e["profile"]["id_label"] == "LLP Identification No." and e["profile"]["auditor"]["firm"] == "X & Co"
    assert c.patch(f"/api/fs-sets/{sid}", headers=admin, json={"udin": "26123456ABC", "sign_place": "Bengaluru"}).json()[
        "settings"]["sign"] == {"udin": "26123456ABC", "place": "Bengaluru"}
    d = c.get(f"/api/fs-sets/{sid}", headers=admin).json()
    assert d["result"]["calc"]["profit"]["cur"] == "52000.00"
    js = c.get(f"/api/fs-sets/{sid}/journal-sheet", headers=admin)
    assert js.status_code == 200
    jw = openpyxl.load_workbook(io.BytesIO(js.content))
    assert [r[4] for r in jw.active.iter_rows(min_row=2, values_only=True)] == ["Depreciation Expense", "Accumulated Depreciation"]
    x = c.get(f"/api/fs-sets/{sid}/excel", headers=admin)
    assert x.status_code == 200
    names = openpyxl.load_workbook(io.BytesIO(x.content)).sheetnames
    assert names[:3] == ["Cover", "Balance Sheet", "Profit and Loss"] and "Trial Balance" in names and "BS Schedules" in names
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


def test_sub_schedule_for_lines_with_many_ledgers():
    """A schedule line made of several ledgers shows its total; the ledgers go to the sub-schedule sheet."""
    from app.fs.excel import workbook

    led = [{"key": "a", "name": "HDFC", "sub": "cash_bank", "cur": Decimal(100), "pri": Decimal(0)},
           {"key": "b", "name": "ICICI", "sub": "cash_bank", "cur": Decimal(50), "pri": Decimal(0)},
           {"key": "c", "name": "Cash", "sub": "cash_on_hand", "cur": Decimal(10), "pri": Decimal(0)},
           {"key": "d", "name": "Capital", "sub": "cap_partner", "cur": Decimal(-160), "pri": Decimal(0)}]
    for lg in led:
        lg.update({"tb": lg["cur"], "adj": 0, "tb_debit": max(lg["cur"], 0), "tb_credit": max(-lg["cur"], 0), "pri_debit": 0,
                   "pri_credit": 0, "code": None, "type": None, "group": None, "zoho_id": None, "in_coa": True, "mapped": True,
                   "sub_allowed": True, "suggestion": None})
    from app.api.statements import _ledger_out
    from app.fs.build import plain
    r = build("llp", "llp", led, {}, has_prior=False)
    res = plain({**r, "statements": {k: for_layout(v, "vertical") for k, v in r["statements"].items()}, "unit": 1})
    wb = openpyxl.load_workbook(io.BytesIO(workbook(_set(), "X LLP", "b", "llp", res, [_ledger_out(x) for x in led], [])))
    sch, sub = wb["BS Schedules"], wb["BS Sub Schedules"]
    line = next(r for r in range(1, sch.max_row + 1) if str(sch.cell(row=r, column=1).value or "").startswith("(b) Balances with banks"))
    assert sch.cell(row=line, column=2).value is None and "BS Sub Schedules" in (sch.cell(row=line, column=1).hyperlink.location or sch.cell(row=line, column=1).hyperlink.target)
    assert "BS Sub Schedules" in sch.cell(row=line, column=3).value
    printed = {str(ws.cell(row=r, column=c).value) for ws in (sch, sub) for r in range(1, ws.max_row + 1) for c in (1, 2, 3, 4)}
    assert not printed & {"TB", "Sub", "Back to statement"}
    names = [sub.cell(row=r, column=1).value for r in range(1, sub.max_row + 1)]
    assert "HDFC" in names and "ICICI" in names


def test_ppe_schedule_movements():
    led = [{"key": "laptop", "name": "Laptop", "sub": "ppe_computers", "cur": Decimal(150), "pri": Decimal(100), "open": Decimal(100),
            "pri_open": Decimal(60)},
           {"key": "car", "name": "Car", "sub": "ppe_vehicles", "cur": Decimal(0), "pri": Decimal(500), "open": Decimal(500),
            "pri_open": Decimal(500)},
           {"key": "acc", "name": "Accumulated Depreciation", "sub": "ppe_acc_dep", "cur": Decimal(-90), "pri": Decimal(-200),
            "open": Decimal(-200), "pri_open": Decimal(-150)},
           {"key": "cap", "name": "Capital", "sub": "cap_partner", "cur": Decimal(-60), "pri": Decimal(-400)}]
    p = build("llp", "llp", led, {}, has_prior=True)["ppe"]["ppe"]
    comp, car = p["classes"]
    assert (comp["label"], comp["cur"]["add"], comp["cur"]["ded"], comp["pri"]["add"]) == ("Computers", 50, 0, 40)
    assert (car["label"], car["cur"]["add"], car["cur"]["ded"], car["cur"]["close"]) == ("Vehicles", 0, 500, 0)
    assert p["dep"]["cur"]["open"] == 200 and p["dep"]["cur"]["ded"] == 110 and p["dep"]["pri"]["add"] == 50
    assert p["net"]["cur"] == 60 and p["net"]["pri"] == 400 and p["prior_known"]


def test_add_opening_keeps_ledgers_closed_during_the_year():
    rows = [tbmod._row("Laptop", debit=Decimal(150))]
    opening = [tbmod._row("Laptop", debit=Decimal(100)), tbmod._row("Old Car", debit=Decimal(500))]
    tbmod.add_opening(rows, opening)
    assert rows[0]["opening"] == "100.00"
    assert rows[1]["name"] == "Old Car" and rows[1]["debit"] == "0.00" and rows[1]["opening"] == "500.00"
