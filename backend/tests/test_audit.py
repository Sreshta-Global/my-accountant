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


def test_lut_on_template():
    inv = normalise("invoice", {"invoice_id": "X", "invoice_number": "E1", "date": "2025-06-01", "customer_id": "C", "total": 10,
                                "currency_code": "USD", "line_items": [{"item_total": 10}]})
    s = NS(luts=[{"fy": "2025-26", "lut": "AD290325000111A", "filed_on": "2025-04-05"}], lut_on_template=True)
    assert gst.lut([inv], {}, s, FROM, TO) == []
    s.luts[0]["filed_on"] = "2025-06-15"
    assert gst.lut([inv], {}, s, FROM, TO)[0]["data"]["problem"] == "Invoice dated before the LUT was filed on 2025-06-15"
    assert gst.lut([inv], {}, None, FROM, TO)[0]["data"]["problem"] == "No LUT recorded in the app for FY 2025-26"
