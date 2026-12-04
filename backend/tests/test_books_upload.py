"""Books uploaded in place of Zoho's API: Zoho module exports and registers read into the documents the GST checks use."""

from datetime import date

import openpyxl

from app.audit import gst, registers as reg


def _xlsx(path, rows, title=None):
    wb = openpyxl.Workbook()
    ws = wb.active
    if title:
        ws.append([title])
    for r in rows:
        ws.append(r)
    wb.save(path)
    return path


BILL_HEAD = ["Bill Date", "Bill ID", "Vendor Name", "Bill Number", "Currency Code", "Exchange Rate", "SubTotal", "Total", "Balance",
             "Bill Status", "Item Name", "Account", "Tax Amount", "Item Total", "GST Treatment", "GST Identification Number (GSTIN)",
             "HSN/SAC", "Tax Name", "Tax Percentage", "Item Type", "Reverse Charge Tax Name", "Reverse Charge Tax Rate", "ITC Eligibility",
             "Customer Name", "CGST", "SGST", "IGST", "CESS"]


def _bill(d, bid, vendor, no, total, bal, item, account, tax, item_total, gstin="29AAACY3314N2ZA", rcm="", rate="", cur="INR", fx=1,
          treatment="business_gst", hsn="", typ="goods", status="Paid"):
    half = tax / 2
    return [d, bid, vendor, no, cur, fx, item_total, total, bal, status, item, account, tax, item_total, treatment, gstin, hsn,
            "GST18" if tax else "", 18 if tax else 0, typ, rcm, rate, "eligible", "Some Customer", half, half, 0, 0]


def test_zoho_bill_export_lines_rcm_and_payments(tmp_path):
    bills = _xlsx(tmp_path / "Bill.xlsx", [BILL_HEAD,
        _bill("2025-04-01", "1", "Landlord", "R1", 63000, 0, "", "Rent", 0, 63000, gstin="", rcm="GST18", rate="18",
              treatment="business_none", typ="service"),
        _bill("2025-04-02", "2", "Yamaha", "Y1", 2360, 2360, "Keyboard", "Inventory", 360, 2000, hsn="92071000", status="Overdue"),
        _bill("2025-04-02", "2", "Yamaha", "Y1", 2360, 2360, "Stand", "Inventory", 0, 0, hsn="92099900", status="Overdue"),
        _bill("2025-04-03", "3", "Club", "C1", 1180, 0, "Membership", "Club Membership Fees", 180, 1000, hsn="", typ="service"),
        _bill("2025-04-04", "4", "Old", "V0", 500, 0, "", "x", 0, 500, status="Void")])
    pays = _xlsx(tmp_path / "Vendor_Payment.xlsx", [
        ["Payment Number", "VendorPayment ID", "Amount", "Date", "Vendor Name", "Bill ID", "Bill Amount", "Bill Payment Applied Date",
         "Bill Date", "Bill Number", "Exchange Rate"],
        ["P1", "9", 64180, "2025-04-05", "Landlord", "1", 63000, "", "2025-04-01", "R1", 1],
        ["P1", "9", 64180, "2025-04-05", "Club", "3", 1180, "", "2025-04-03", "C1", 1]])
    fb, fp = reg.read_register(bills), reg.read_register(pays)
    assert fb["kind"] == "bill" and fp["kind"] == "vendorpayment"
    assert fb["columns"]["party"] == "Vendor Name"  # not the customer a bill is billable to
    assert fb["skipped"] == {"void": 1} and fb["lines"]
    assert (fb["date_from"], fb["date_to"]) == ("2025-04-01", "2025-04-30")
    b = reg.assemble([fb, fp])
    by = {d["number"]: d for d in b["bill"]}
    rent, yam = by["R1"], by["Y1"]
    assert rent["rcm"] and rent["lines"][0]["rcm_tax"] == 11340.0 and rent["payments"] == [{"date": "2025-04-05", "amount": 63000.0}]
    assert "payments" not in rent["gaps"]
    assert len(yam["lines"]) == 2 and yam["total"] == 2360 and yam["heads"]["cgst"] == 180
    assert "payments" not in yam["gaps"]  # nothing paid, and nothing missing
    found = gst.rule37(b["bill"], date(2025, 4, 1), date(2025, 12, 31))
    assert [f["doc_no"] for f in found] == ["Y1"] and found[0]["data"]["status"] == "Not paid"
    from app.audit.itc_rules import BUILTIN

    blocked = gst.blocked(b["bill"], b["vendors"], BUILTIN, date(2025, 4, 1), date(2025, 4, 30))
    assert [f["doc_no"] for f in blocked] == ["C1"]


def test_paid_without_payment_dates_uses_balance(tmp_path):
    bills = _xlsx(tmp_path / "Bill.xlsx", [BILL_HEAD,
        _bill("2025-04-02", "2", "Yamaha", "Y1", 2360, 1000, "Keyboard", "Inventory", 360, 2000, hsn="92071000")])
    b = reg.assemble([reg.read_register(bills)])
    d = b["bill"][0]
    assert "payments" in d["gaps"]
    f = gst.rule37(b["bill"], date(2025, 4, 1), date(2025, 12, 31))[0]
    assert f["data"]["unpaid_at_180"] == 1000 and "register's balance" in f["data"]["status"]


def test_zoho_invoice_details_report_and_replacement(tmp_path):
    head = ["invoice_id", "status", "date", "invoice_number", "customer_name", "amount_without_tax", "bcy_total", "bcy_balance", "sgst",
            "cgst", "igst", "cess", "gst_no", "gst_treatment", "currency_code", "customer_id", "exchange_rate", "inv_type"]
    rep = _xlsx(tmp_path / "Invoice Details.xlsx", [head,
        ["1", "paid", "2025-04-01", "A1", "Asha", 100, 118, 0, 9, 9, 0, 0, None, "consumer", "INR", "c1", 1, "invoice"],
        ["2", "paid", "2025-04-02", "A2", "Ravi", 500, 500, 0, 0, 0, 0, 0, None, "consumer", "INR", "c2", 1, "bill_of_supply"],
        ["3", "void", "2025-04-03", "A3", "Ravi", 50, 50, 0, 0, 0, 0, 0, None, "consumer", "INR", "c2", 1, "invoice"]],
        title="Horizon\nInvoice Details\n\nFrom 01/04/2025 To 30/06/2025")
    f = reg.read_register(rep)
    assert f["kind"] == "invoice" and not f["lines"] and (f["date_from"], f["date_to"]) == ("2025-04-01", "2025-06-30")
    assert "notes" in f["gaps"] and "payments" in f["gaps"]
    nil, _ = gst.nil_exempt(reg.assemble([f])["invoice"], {}, date(2025, 4, 1), date(2025, 6, 30))
    assert [(x["doc_no"], x["data"]["category"]) for x in nil] == [("A2", "Exempt")]
    # a later file for April alone replaces what the first had for April, and keeps the rest
    again = _xlsx(tmp_path / "Invoice2.csv.xlsx", [head,
        ["1", "paid", "2025-04-01", "A1", "Asha", 200, 236, 0, 18, 18, 0, 0, None, "consumer", "INR", "c1", 1, "invoice"]],
        title="Horizon\nInvoice Details\n\nFrom 01/04/2025 To 01/04/2025")
    b = reg.assemble([f, reg.read_register(again)])
    assert [(d["number"], d["total"]) for d in b["invoice"]] == [("A1", 236.0), ("A2", 500.0)]


def test_coverage_notes():
    files = [{"kind": "bill", "date_from": "2025-04-01", "date_to": "2025-06-30"}]
    notes = reg.coverage_notes(files, {"bill": (date(2025, 4, 1), date(2025, 9, 30)), "invoice": (date(2025, 4, 1), date(2025, 9, 30))})
    assert notes == ["Bills: nothing uploaded for 01-Jul-2025 to 30-Sep-2025.", "No invoices file uploaded."]


def test_zoho_api_documents_unchanged():
    """Documents read from Zoho carry no gaps, so the checks treat them as before."""
    d = {"payments": [{"date": "2025-01-01", "amount": 5}], "credits": [], "total": 10, "balance": 0, "date": "2025-01-01"}
    assert gst._paid(d) == (d["payments"], [])
