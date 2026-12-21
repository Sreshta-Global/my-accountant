"""GST audit checks on their own: documents as app.audit.fetch.normalise gives them."""

from datetime import date
from types import SimpleNamespace as NS

from app.audit import gst
from app.audit.fetch import normalise
from app.audit.itc_rules import BUILTIN, match_account, match_hsn

FROM, TO = date(2025, 4, 1), date(2026, 3, 31)


def bill(i, d, lines, **kw):
    return normalise("bill", {"bill_id": i, "bill_number": i, "date": d, "vendor_id": "V", "vendor_name": "Vendor", "line_items": lines, **kw})


def test_rules_match():
    assert match_hsn(BUILTIN, "8703 23").code == "hsn-motor-car"
    assert match_hsn(BUILTIN, "996334").code == "hsn-outdoor-catering"  # the longer prefix wins over food service
    assert match_hsn(BUILTIN, "996311") is None  # hotel stays are allowed
    assert match_account(BUILTIN, "Staff Welfare Expenses").code == "acc-food"
    assert match_account(BUILTIN, "Gifts to customers").code == "acc-gifts"
    assert match_account(BUILTIN, "Rent Expense") is None
    assert match_account(BUILTIN, "Scabbard") is None  # words, not letters


def test_inclusive_tax_foreign_currency_and_16_4():
    b = normalise("bill", {"bill_id": "1", "date": "2025-06-01", "is_inclusive_tax": True, "exchange_rate": 2, "total": 118,
                           "line_items": [{"item_total": 118, "tax_percentage": 18, "tax_id": "T"}]})
    assert (b["lines"][0]["taxable"], b["lines"][0]["tax"], b["total"]) == (200, 36, 236)
    late = bill("L1", "2025-06-01", [{"item_total": 1000, "tax_percentage": 18, "tax_id": "T", "account_name": "Rent"}],
                created_time="2026-12-02T09:00:00+0530")
    comp = bill("C1", "2025-06-01", [{"item_total": 1000, "tax_percentage": 5, "tax_id": "T", "account_name": "Rent"}],
                gst_treatment="business_registered_composition")
    fs = gst.blocked([late, comp], {}, BUILTIN, FROM, TO)
    assert [(f["data"]["section"], f["level"]) for f in fs] == [("16(4)", "restricted"), ("17(5)(e)", "blocked")]
    # credit already marked ineligible in Zoho is not flagged
    skip = bill("S1", "2025-06-01", [{"item_total": 1000, "tax_percentage": 18, "tax_id": "T", "account_name": "Staff Welfare",
                                      "itc_eligibility": "ineligible_section17"}])
    assert gst.blocked([skip], {}, BUILTIN, FROM, TO) == []


def test_rule37_part_paid_and_credit_note():
    b = bill("P1", "2025-05-01", [{"item_total": 10000, "tax_percentage": 18, "tax_id": "T"}], total=11800, balance=0,
             payments=[{"date": "2025-06-01", "amount": 5900}, {"date": "2026-01-10", "amount": 4720}],
             vendor_credits=[{"date": "2025-07-01", "amount": 1180}])
    f = gst.rule37([b], FROM, TO)[0]["data"]
    assert (f["paid_by_180"], f["unpaid_at_180"], f["itc_reverse"]) == (7080, 4720, 720)
    assert f["status"].startswith("Paid late on 2026-01-10")


def test_rule37_year_takes_bills_whose_180_days_end_in_the_year():
    from app.audit.recon import rule37_year

    line = [{"item_total": 10000, "tax_percentage": 18, "tax_id": "T", "tax_name": "GST18"}]
    old = bill("O1", "2024-06-01", line, total=11800, balance=11800)  # 180 days ran out in FY 2024-25: that year's reversal
    prior = bill("B1", "2024-11-01", line, total=11800, balance=11800)  # 180 days ran out 30-Apr-2025: this year's
    late = bill("L1", "2025-11-01", line, total=11800, balance=11800)  # 180 days run out after 31-Mar-2026: next year's
    this = bill("T1", "2025-05-01", line, total=11800, balance=0, payments=[{"date": "2026-01-10", "amount": 11800}])
    found = {f["doc_no"]: f["data"]["falls_in"] for f in gst.rule37([old, prior, late, this], FROM, TO)}
    assert found == {"O1": "2024-25", "B1": "2025-26", "T1": "2025-26"}
    r = rule37_year([old, prior, late, this], FROM, TO, "KA")
    assert (r["cgst"], r["sgst"], r["igst"]) == (1800, 1800, 0)  # B1 and T1, 1,800 each


def test_lut_on_template():
    inv = normalise("invoice", {"invoice_id": "X", "invoice_number": "E1", "date": "2025-06-01", "customer_id": "C", "total": 10,
                                "currency_code": "USD", "line_items": [{"item_total": 10}]})
    s = NS(luts=[{"fy": "2025-26", "lut": "AD290325000111A", "filed_on": "2025-04-05"}], lut_on_template=True)
    assert gst.lut([inv], {}, s, FROM, TO) == []
    s.luts[0]["filed_on"] = "2025-06-15"
    assert gst.lut([inv], {}, s, FROM, TO)[0]["data"]["problem"] == "Invoice dated before the LUT was filed on 2025-06-15"
    assert gst.lut([inv], {}, None, FROM, TO)[0]["data"]["problem"] == "No LUT recorded in the app for FY 2025-26"


def test_returns_excel(tmp_path):
    import openpyxl

    from app.audit.returns import period_from_name, period_from_text, read_return

    # the offline tool's GSTR-1 Excel: no tax columns, worked out from the rate and place of supply
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "b2b,sez,de"
    ws.append(["Summary For B2B, SEZ, DE (4A, 4B, 6B, 6C)"])
    ws.append(["GSTIN/UIN of Recipient", "Receiver Name", "Invoice Number", "Invoice date", "Invoice Value", "Place Of Supply",
               "Reverse Charge", "Applicable % of Tax Rate", "Invoice Type", "E-Commerce GSTIN", "Rate", "Taxable Value", "Cess Amount"])
    ws.append(["27AABCA4321K1ZW", "Acme", "S-1", "01-Sep-2025", 1180, "27-Maharashtra", "N", None, "Regular B2B", None, 18, 1000, 0])
    ws.append(["29AAECM1111D1Z2", "Mysore", "S-2", "02-Sep-2025", 590, "29-Karnataka", "N", None, "Regular B2B", None, 18, 500, 0])
    cs = wb.create_sheet("b2cs")
    cs.append(["Type", "Place Of Supply", "Applicable % of Tax Rate", "Rate", "Taxable Value", "Cess Amount", "E-Commerce GSTIN"])
    cs.append(["OE", "29-Karnataka", None, 5, 2000, 0, None])
    p = tmp_path / "GSTR1_092025.xlsx"
    wb.save(p)
    # the client is in Karnataka: the GSTIN is on the file? no; the state comes from the GSTIN when found, else IGST throughout
    r = read_return(p)
    assert r["kind"] == "GSTR1" and r["period"] == "2025-09" and r["source"] == "excel"
    assert r["tables"]["b2b"]["taxable"] == 1500 and r["tables"]["b2b"]["igst"] == 270
    assert r["tables"]["b2cs"]["taxable"] == 2000 and {d["no"] for d in r["docs"]} == {"S-1", "S-2"}

    # GSTR-2A Excel from the portal
    wb = openpyxl.Workbook()
    rm = wb.active
    rm.title = "Read me"
    rm.append(["Goods and Services Tax - GSTR 2A"])
    rm.append(["GSTIN", "29AAKFH1234M1Z4"])
    rm.append(["Financial Year", "2025-26"])
    rm.append(["Tax Period", "September"])
    b = wb.create_sheet("B2B")
    b.append(["GSTIN of supplier", "Trade/Legal name of the Supplier", "Invoice details", None, None, None, "Place of supply",
              "Supply Attract Reverse Charge", "Rate (%)", "Taxable Value (₹)", "Tax Amount", None, None, None])
    b.append([None, None, "Invoice number", "Invoice type", "Invoice Date", "Invoice Value (₹)", None, None, None, None,
              "Integrated Tax (₹)", "Central Tax (₹)", "State/UT tax (₹)", "Cess (₹)"])
    b.append(["27AAJCA1234B1Z9", "Cloud Hosting Co", "CH-1", "Regular", "01-09-2025", 1180, "29-Karnataka", "N", 18, 1000, 180, 0, 0, 0])
    p = tmp_path / "2A.xlsx"
    wb.save(p)
    r = read_return(p)
    assert (r["kind"], r["period"], r["gstin"]) == ("GSTR2A", "2025-09", "29AAKFH1234M1Z4")
    assert r["tables"]["b2b"]["igst"] == 180 and r["docs"][0]["party"] == "Cloud Hosting Co"

    assert period_from_name("29AAKFH1234M1Z4_GSTR3B_032026.pdf") == "2026-03"
    assert period_from_name("GSTR1 Jan-26.json") == "2026-01"
    assert period_from_text("Financial Year 2025-26 Tax Period February") == "2026-02"


def test_money_of_empty_sum():
    from app.bills.extract import money

    assert money(sum((), 0)) == "0.00"
