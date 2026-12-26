"""TDS check: entries as app.audit.tds_books gives them, judged by app.audit.tds."""

import io
import time
from datetime import date

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.audit import tds_rules as tr
from app.audit import tds_setup as ts
from app.audit.tds import Check, _inr
from app.main import app
from tests.test_tally import GROUPS, login, run_jobs

MAP = {"Professional Fees": "194J-P", "Contract Charges": "194C", "Office Rent": "194I-B", "Commission": "194H", "Purchases": "194Q", "Salaries": "192",
       "Interest on Loan": "194A", "Partner Remuneration": "194T"}
PARTIES = {"asha rao": {"name": "Asha Rao", "pan": "ABCPR1234K", "gstin": "", "overseas": False},
           "asha rao (blr)": {"name": "Asha Rao (Blr)", "pan": "ABCPR1234K", "gstin": "", "overseas": False},
           "build co": {"name": "Build Co", "pan": "", "gstin": "29AABCB1234C1Z5", "overseas": False},
           "no pan": {"name": "No Pan", "pan": "", "gstin": "", "overseas": False},
           "us llc": {"name": "US LLC", "pan": "", "gstin": "", "overseas": True}}
FIRM = {"kind": "firm", "turnover": None, "nature": "business"}
_n = 0


def entry(when, lines, kind="bill", party="", sections=(), text=""):
    global _n
    _n += 1
    g = {"Accounts Payable": "accounts payable", "TDS Payable": "other current liability", "HDFC": "bank", "Input IGST": "other current asset",
         "Expenses Payable": "other current liability", "Capital - Ravi": "equity", "Loan from Mehta": "long term liability"}
    return {"id": f"D{_n}", "kind": kind, "number": f"N{_n}", "date": when, "party": party, "text": text, "sections": list(sections),
            "lines": [{"ledger": n, "group": g.get(n, "expense"), "amount": a, "party": party if n == "Accounts Payable" else ""} for n, a in lines]}


def bill(when, party, ledger, amount, tds=0.0, gst=0.0, **kw):
    ln = [(ledger, amount), ("Accounts Payable", -(amount + gst - tds))]
    return entry(when, ln + ([("Input IGST", gst)] if gst else []) + ([("TDS Payable", -tds)] if tds else []), party=party, **kw)


def check(vs, payer=FIRM, rules=(), rates=None, to=date(2026, 3, 31)):
    is_tds = lambda n, g: ts.is_tds_ledger(n, g)  # noqa: E731
    found, summary, notes = Check(vs, MAP, is_tds, tr.tds_family, PARTIES, list(rules), payer, tr.table(rates), to).run()
    return found, {s["section"]: s for s in summary}, notes


def by(found, code):
    return [f for f in found if f["check"] == code]


def test_nothing_flagged_when_compliant():
    vs = [bill("2025-04-10", "Asha Rao", "Professional Fees", 50000),  # exactly the limit: not over it
          bill("2025-05-01", "Build Co", "Contract Charges", 30000),
          bill("2025-06-01", "Build Co", "Contract Charges", 50000, 1000, 9000),
          bill("2025-06-05", "Asha Rao", "Office Rent", 50000)]
    assert check(vs)[0] == []


def test_crossing_the_yearly_limit_makes_earlier_bills_liable_across_vendor_accounts():
    vs = [bill("2025-04-10", "Asha Rao", "Professional Fees", 30000), bill("2025-07-10", "Asha Rao (Blr)", "Professional Fees", 25000)]
    f, s, _ = check(vs)
    nd = by(f, "not_deducted")
    assert sorted(x["data"]["due"] for x in nd) == [2500, 3000] and len(f) == 2
    assert s["194J-P"]["disallow"] == 16500 and s["194J-P"]["shortfall"] == 5500 and s["194J-P"]["parties"] == 1
    # the whole of it deducted on the bill that crosses the limit is right
    vs[1] = bill("2025-07-10", "Asha Rao", "Professional Fees", 25000, 5500)
    assert check(vs)[0] == []
    # or in a journal of its own
    vs[1] = bill("2025-07-10", "Asha Rao", "Professional Fees", 25000)
    vs.append(entry("2025-07-31", [("Accounts Payable", 5500), ("TDS Payable", -5500)], "journal", "Asha Rao"))
    assert check(vs)[0] == []


def test_contract_single_and_yearly_limits_and_rate_by_pan():
    f, _, _ = check([bill("2025-05-01", "Asha Rao", "Contract Charges", 40000), bill("2025-06-01", "Asha Rao", "Contract Charges", 20000)])
    assert [(x["data"]["due"], x["data"]["limit"], x["data"]["rate"]) for x in f] == [(400, 30000, "1")]
    assert "for one sum" in f[0]["data"]["problem"]
    f, _, _ = check([bill(f"2025-0{m}-01", "Build Co", "Contract Charges", 28000) for m in (4, 5, 6, 7)])
    assert len(f) == 4 and all(x["data"]["due"] == 560 for x in f)  # 1,12,000 in the year, PAN from the GSTIN: a company, 2%


def test_rent_is_judged_by_month_from_april_2025_and_by_year_before():
    f, _, _ = check([bill("2025-05-01", "Build Co", "Office Rent", 30000), bill("2025-05-20", "Build Co", "Office Rent", 25000),
                     bill("2025-06-01", "Build Co", "Office Rent", 30000)])
    assert sorted(x["data"]["doc_date"] for x in f) == ["2025-05-01", "2025-05-20"]
    old = [bill(f"2024-{m:02}-01", "Build Co", "Office Rent", 30000) for m in range(4, 12)]
    assert check(old, to=date(2025, 3, 31))[0] == []  # 2,40,000
    assert len(check(old + [bill("2024-12-01", "Build Co", "Office Rent", 1000)], to=date(2025, 3, 31))[0]) == 9


def test_short_no_pan_wrong_section_on_gst_and_excess():
    f, _, _ = check([bill("2025-05-01", "Build Co", "Professional Fees", 100000, 2000)])
    assert (f[0]["check"], f[0]["data"]["shortfall"], f[0]["data"]["disallow"]) == ("short", 8000, 24000)
    f, _, _ = check([bill("2025-05-01", "No Pan", "Professional Fees", 100000, 10000)])
    assert [x["check"] for x in f] == ["short", "pan"] and f[0]["data"]["due"] == 20000 and "No PAN" in f[0]["data"]["problem"]
    f, _, _ = check([bill("2025-05-01", "Build Co", "Professional Fees", 100000, 2000, sections=["194C"])])
    assert [(x["check"], x["data"]["used"], x["tax"]) for x in f] == [("section", "194C", 8000)]
    f, _, _ = check([bill("2025-05-01", "Build Co", "Professional Fees", 100000, 11800, 18000)])
    assert [(x["check"], x["tax"]) for x in f] == [("on_gst", 1800)]
    f, _, _ = check([bill("2025-05-01", "Build Co", "Commission", 100000, 5000)])  # 5% was the rate until 30-Sep-2024
    assert [(x["check"], x["tax"]) for x in f] == [("excess", 3000)]
    assert check([bill("2024-05-01", "Build Co", "Commission", 100000, 5000)], to=date(2025, 3, 31))[0] == []
    # GST without credit sits in the expense: TDS on the amount before it is right
    assert check([bill("2025-05-01", "Build Co", "Professional Fees", 118000, 10000)])[0] == []


def test_direct_payments_provisions_and_deposits():
    vs = [entry("2025-05-01", [("Professional Fees", 60000), ("HDFC", -60000)], "payment", text="Paid to auditor"),
          entry("2025-05-02", [("Professional Fees", 5000), ("HDFC", -5000)], "expense", "Asha Rao"),
          entry("2025-05-07", [("TDS Payable", 9000), ("HDFC", -9000)], "payment"),
          entry("2025-05-08", [("Interest on Loan", 90000), ("HDFC", -90000)], "payment"),
          entry("2026-03-31", [("Professional Fees", 75000), ("Expenses Payable", -75000)], "journal")]
    f, _, _ = check(vs)
    d = by(f, "direct")
    assert [(x["level"], x["amount"], x["data"]["party"]) for x in d] == [("high", 60000, ""), ("warning", 5000, "Asha Rao")]
    assert [x["data"]["against"] for x in by(f, "provision")] == ["Expenses Payable"] and len(f) == 3


def test_partners_goods_loans_salary_and_foreign():
    vs = [entry("2026-03-31", [("Partner Remuneration", 200000), ("Capital - Ravi", -200000)], "journal"),
          entry("2025-06-30", [("Interest on Loan", 12000), ("Loan from Mehta", 8000), ("HDFC", -20000)], "payment"),
          bill("2025-06-01", "US LLC", "Professional Fees", 500000),
          bill("2025-06-01", "Build Co", "Purchases", 6000000),
          entry("2025-04-30", [("Salaries", 1500000), ("HDFC", -1500000)], "journal")]
    f, _, notes = check(vs)
    assert {(x["data"]["section"], x["party"]) for x in by(f, "not_deducted")} == {("194T", "Capital - Ravi"), ("194A", "Loan from Mehta")}
    assert [x["party"] for x in by(f, "foreign")] == ["US LLC"] and len(by(f, "salary")) == 1
    assert any("194Q" in n for n in notes)
    f, _, _ = check(vs, {"kind": "company", "turnover": 20_00_00_000, "nature": "business"})
    q = [x for x in by(f, "not_deducted") if x["data"]["section"] == "194Q"]
    assert [x["data"]["due"] for x in q] == [1000]  # 0.1% of the 10 lakh over 50 lakh
    assert not [x for x in f if x["data"].get("section") == "194T"]


def test_party_rules_new_act_and_own_rates():
    vs = [bill("2026-05-01", "Build Co", "Contract Charges", 200000, 1000)]
    f, _, _ = check(vs, to=date(2026, 12, 31))
    assert f[0]["data"]["section"] == "393(1) [6(i)] (old 194C)"
    assert check(vs, rules=[{"party": "build co", "rule": "exempt", "section": "194C"}], to=date(2026, 12, 31))[0] == []
    assert check(vs, rules=[{"party": "Build Co", "rule": "lower", "rate": 0.5, "from": "2026-04-01", "to": "2027-03-31"}], to=date(2026, 12, 31))[0] == []
    own = [{"section": "194C", "from": "2026-04-01", "single": None, "limit": 300000, "period": "year", "ind": 1, "other": 2, "excess": False}]
    assert check(vs, rates=own, to=date(2026, 12, 31))[0] == []


def test_debit_note_and_one_journal_for_many():
    vs = [bill("2025-05-01", "Build Co", "Professional Fees", 100000, 10000), bill("2025-06-01", "Build Co", "Professional Fees", -20000)]
    assert check(vs)[0] == []
    j = entry("2025-05-01", [("Professional Fees", 200000), ("Accounts Payable", -90000), ("Accounts Payable", -90000), ("TDS Payable", -20000)], "journal")
    j["lines"][1]["party"], j["lines"][2]["party"] = "Asha Rao", "Build Co"
    assert check([j])[0] == []


@pytest.mark.parametrize("name,sec", [("Legal & Professional Charges", "194J-P"), ("Audit Fees", "194J-P"), ("Office Rent", "194I-B"), ("Machinery Hire Charges", "194I-P"),
                                      ("Brokerage & Commission", "194H"), ("Freight Inward", "194C"), ("Salaries and Wages", "192"), ("Interest on TDS", ""),
                                      ("Partner's Remuneration", "194T"), ("Bank Charges", ""), ("Rent for Machinery", "194I-P"), ("Depreciation", "")])
def test_ledger_suggestions(name, sec):
    assert tr.guess(name) == sec


def test_ledger_kinds_and_money():
    assert ts.is_tds_ledger("TDS Payable", "other current liability") and ts.is_tds_ledger("TDS on Contract 194C", "duties & taxes")
    assert not ts.is_tds_ledger("TDS Receivable", "other current asset") and not ts.is_tds_ledger("Interest on TDS", "expense")
    assert (_inr(1234567), _inr(50000), _inr(999), _inr(100000)) == ("12,34,567", "50,000", "999", "1,00,000")
    assert tr.tds_family("contract_payments_other_individual_or_huf") == "194C" and tr.tds_family("professional_fees") == "194J"


def test_every_deviation_has_a_valid_sheet_name():
    from app.audit.tds import CHECKS
    from app.audit.tds_excel import sheet_name

    names = [sheet_name(t) for _, t, _, _ in CHECKS]
    wb = openpyxl.Workbook()
    assert [wb.create_sheet(n).title for n in names] == names


# ---- end to end, from Tally ----------------------------------------------------------------------------------------
LEDGERS = """<ENVELOPE><BODY><DATA><COLLECTION>
<LEDGER NAME="HDFC Bank"><GUID>t-1</GUID><PARENT>Bank Accounts</PARENT></LEDGER>
<LEDGER NAME="Professional Fees"><GUID>t-2</GUID><PARENT>Office Costs</PARENT></LEDGER>
<LEDGER NAME="TDS Payable - Contract"><GUID>t-3</GUID><PARENT>Duties &amp; Taxes</PARENT></LEDGER>
<LEDGER NAME="CA Kumar"><GUID>t-4</GUID><PARENT>Sundry Creditors</PARENT><INCOMETAXNUMBER>AAKPK1234L</INCOMETAXNUMBER></LEDGER>
</COLLECTION></DATA></BODY></ENVELOPE>"""


def _v(guid, when, base, no, rows):
    ents = "".join(f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{n}</LEDGERNAME><AMOUNT>{a:.2f}</AMOUNT></ALLLEDGERENTRIES.LIST>" for n, a in rows)
    return (f"<VOUCHER><DATE>{when}</DATE><GUID>{guid}</GUID><VOUCHERTYPENAME>{base}</VOUCHERTYPENAME><MABASETYPE>{base}</MABASETYPE>"
            f"<VOUCHERNUMBER>{no}</VOUCHERNUMBER>{ents}</VOUCHER>")


VOUCHERS = "<ENVELOPE><BODY><DATA><COLLECTION>" + _v("a", "20250405", "Journal", 1, [("Professional Fees", -40000), ("CA Kumar", 40000)]) + \
    _v("b", "20250420", "Journal", 2, [("Professional Fees", -60000), ("CA Kumar", 58800), ("TDS Payable - Contract", 1200)]) + \
    _v("c", "20250425", "Payment", 3, [("Professional Fees", -9000), ("HDFC Bank", 9000)]) + "</COLLECTION></DATA></BODY></ENVELOPE>"


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


def _wait(c, h, rid):
    for _ in range(300):
        run = c.get(f"/api/audit-runs/{rid}", headers=h).json()
        if run["status"] != "running":
            return run
        time.sleep(0.1)
    raise AssertionError("still running")


def test_tally_setup_run_excel_and_lock(c):
    admin, staff = login(c, "admin@sreshta.local"), login(c, "staff@sreshta.local")
    key = c.post("/api/admin/tally/connectors", headers=admin, json={"name": "TDS PC"}).json()["key"]
    h = {"Authorization": f"Bearer {key}"}
    c.post("/api/tally-agent/hello", headers=h, json={"version": "1.0.0", "tally_ok": True, "product": "TallyPrime"})
    run_jobs(c, key, {"companies": '<ENVELOPE><BODY><DATA><COLLECTION><COMPANY NAME="TDS Co"><GUID>q</GUID></COMPANY></COLLECTION></DATA></BODY></ENVELOPE>'})
    cid = c.post("/api/admin/clients", headers=admin, json={"name": "TDS Co"}).json()["id"]
    oid = c.post(f"/api/admin/clients/{cid}/orgs", headers=admin, json={"name": "TDS Co", "provider": "tally"}).json()["id"]
    c.put(f"/api/admin/orgs/{oid}/tally-company", headers=admin, json={"company": "TDS Co"})
    sid = next(u["id"] for u in c.get("/api/admin/users", headers=admin).json() if u["email"] == "staff@sreshta.local")
    c.put(f"/api/admin/users/{sid}/grants", headers=admin, json={"client_id": cid, "permissions": ["compliance:view", "compliance:prepare"]})
    body = {"org_id": oid, "area": "income_tax", "period_from": "2025-04-01", "period_to": "2026-03-31"}
    start = lambda who: c.post(f"/api/clients/{cid}/audit-runs", headers=who, json=body)  # noqa: E731
    assert "Sync from Tally" in start(staff).json()["detail"]
    c.post(f"/api/orgs/{oid}/tally/vouchers", headers=admin, json={"date_from": "2025-04-01", "date_to": "2025-04-30"})
    assert run_jobs(c, key, {"groups": GROUPS, "ledgers": LEDGERS, "vouchers": VOUCHERS})[-1] == ("vouchers", "done")
    assert "Who deducts" in start(staff).json()["detail"]

    st = c.get(f"/api/orgs/{oid}/tds-setup?fy=2025-26", headers=staff).json()
    assert [(x["name"], x["section"], x["saved"]) for x in st["ledgers"]] == [("Professional Fees", "194J-P", False)]
    assert [(x["name"], x["on"], x["family"]) for x in st["tds_ledgers"]] == [("TDS Payable - Contract", True, "194C")]
    put = lambda who, **kw: c.put(f"/api/orgs/{oid}/tds-setup", headers=who, json={"fy": "2025-26", **kw})  # noqa: E731
    assert put(staff, payer={"kind": "company", "turnover": None}).status_code == 200
    assert put(staff, ledgers={"Nope": "194C"}).status_code == 400
    assert put(staff, ledgers={"Professional Fees": "194J-P"}).status_code == 200
    assert c.post(f"/api/orgs/{oid}/tds-setup/confirm", headers=staff, json={"fy": "2025-26"}).status_code == 403

    r = _wait(c, staff, start(staff).json()["id"])
    assert r["status"] == "ready", r["stats"]
    got = {f["check"]: f for f in r["findings"]}
    assert set(got) == {"not_deducted", "section", "direct"}, [(f["check"], f["data"]) for f in r["findings"]]
    assert got["not_deducted"]["data"]["due"] == 4000 and got["section"]["data"]["shortfall"] == 4800 and got["section"]["data"]["pan"] == "AAKPK1234L"
    assert any("No vouchers read from Tally for May 2025" in n for n in r["stats"]["notes"])
    assert c.post(f"/api/audit-runs/{r['id']}/tds-lock", headers=staff).status_code == 409  # the mapping isn't confirmed
    c.put(f"/api/audit-findings/{got['direct']['id']}", headers=staff, json={"reviewed": True, "remark": "asked the client"})

    assert c.post(f"/api/orgs/{oid}/tds-setup/confirm", headers=admin, json={"fy": "2025-26"}).json()["confirmed"]["by"]
    r = _wait(c, staff, start(staff).json()["id"])
    assert r["stats"]["carried"] == 1
    assert c.post(f"/api/audit-runs/{r['id']}/tds-lock", headers=staff).status_code == 200
    assert start(staff).status_code == 409 and c.delete(f"/api/audit-runs/{r['id']}", headers=staff).status_code == 409
    assert c.put(f"/api/audit-findings/{r['findings'][0]['id']}", headers=staff, json={"reviewed": True}).status_code == 409
    x = c.get(f"/api/audit-runs/{r['id']}/excel", headers=staff)
    assert "FINAL" in x.headers["content-disposition"]
    wb = openpyxl.load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Summary", "TDS not deducted", "Wrong section", "Paid without a bill or party led"[:31], "Ledger mapping"]
    assert wb["TDS not deducted"]["A2"].value == "CA Kumar"
    assert c.post(f"/api/orgs/{oid}/tds-unlock", headers=staff, json={"fy": "2025-26", "reason": "x"}).status_code == 403
    assert c.post(f"/api/orgs/{oid}/tds-unlock", headers=admin, json={"fy": "2025-26", "reason": "late bill"}).status_code == 200
    assert put(staff, ledgers={"Professional Fees": "194J-T"}).json()["confirmed"] is None  # a changed mapping is confirmed again

    # the kept vouchers stay out of the GST checks
    from app.audit import registers as reg
    from app.core.db import session_factory, set_tenant
    with session_factory()() as db:
        set_tenant(db, None, True)
        assert "voucher" not in {f["kind"] for f in reg.stored(db, oid)}


def test_firm_rates(c):
    admin, staff = login(c, "admin@sreshta.local"), login(c, "staff@sreshta.local")
    row = {"section": "194H", "from": "2027-04-01", "limit": 25000, "period": "year", "ind": 2, "other": 2}
    assert c.put("/api/tds-rates", headers=staff, json={"rows": [row]}).status_code == 403
    rows = c.put("/api/tds-rates", headers=admin, json={"rows": [row]}).json()["rows"]
    assert [r["limit"] for r in rows if r["section"] == "194H" and r["own"]] == [25000]
    assert c.put("/api/tds-rates", headers=admin, json={"rows": [row, row]}).status_code == 400
    c.put("/api/tds-rates", headers=admin, json={"rows": []})


def test_turnover_limit_is_only_for_individuals():
    from app.audit import tds_setup as ts
    for kind in ("company", "firm"):
        for turnover in (None, 0, 10_00_000):
            p = {"kind": kind, "turnover": turnover, "nature": "business"}
            assert ts.missing(p) is None and ts.must_deduct(p)
    p = {"kind": "individual", "turnover": None, "nature": "business"}
    assert ts.missing(p)
    assert not ts.must_deduct({**p, "turnover": 90_00_000}) and ts.must_deduct({**p, "turnover": 1_10_00_000})


def test_zoho_pages_wrongly_called_the_last():
    from app.zoho import ledger
    from app.zoho.client import ZohoClient
    pages = {}
    z = ZohoClient.__new__(ZohoClient)
    z.get = lambda path, page=1, **kw: {**pages[path](page)}
    acc = [{"account_id": i} for i in range(432)]
    cut = [acc[:200], acc[200:370], acc[370:], []]
    pages["/chartofaccounts"] = lambda p: {"chartofaccounts": cut[p - 1], "page_context": {"has_more_page": False}}
    assert len(z.accounts()) == 432
    bills = [{"bill_id": i} for i in range(250)]
    pages["/bills"] = lambda p: {"bills": bills[(p - 1) * 200:p * 200], "page_context": {"has_more_page": False}}
    assert len(z.get_all("/bills", "bills")) == 250
    pages["/bills"] = lambda p: {"bills": bills[:200], "page_context": {"has_more_page": False}}  # gives page 1 whatever is asked
    assert len(z.get_all("/bills", "bills")) == 200
    rows = [{"date": "2025-05-01", "account_id": "A", "transaction_type": "bill", "debit": 1} for _ in range(230)]
    pages["/reports/accounttransaction"] = lambda p: {"account_transactions": [{"account_transactions": rows[(p - 1) * 200:p * 200]}],
                                                      "page_context": {"has_more_page": False, "total": 230}}
    assert len(ledger.report_rows(z.get, date(2025, 5, 1), date(2025, 5, 31))) == 230


def test_section_suggested_from_real_ledger_names():
    assert tr.guess("Hiring Cost") == "194J-P" and tr.guess("Employee Salary_v1") == "192"
    assert tr.guess("Contract Assets") == "" and tr.guess("Contract Charges") == "194C"
