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


def test_csv_item_with_inch_mark_and_read_again(tmp_path):
    """A Zoho CSV with an item name like 14"" plus a comma, first seen after 4 KB, keeps its columns;
    the Read files again endpoint re-reads kept files from their stored upload."""
    import csv
    import io

    from fastapi.testclient import TestClient
    from sqlalchemy import select

    from app.core.db import session_factory, set_tenant
    from app.main import app
    from app.models import BooksFile, Client, Org, Upload, User

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(BILL_HEAD)
    for i in range(40):
        w.writerow(_bill("2025-07-01", str(i), "Vendor", f"B{i}", 1180, 0, f"Plain item {i}", "Inventory", 180, 1000))
    w.writerow(_bill("2025-07-10", "X", "Deccan", "DSKA/0292", 119925, 0, 'Evans 14" Snare Wire, 30 Strands', "Inventory",
                     18293.64, 101631.36))
    text = buf.getvalue()
    assert text.index('14""') > 4096
    got = reg.read_register((tmp_path / "Bill.csv").write_text(text) and tmp_path / "Bill.csv")
    by = {d["number"]: d for d in got["docs"]}
    assert by["DSKA/0292"]["tax_total"] == 18293.64 and not got["warnings"]

    with session_factory()() as db:
        set_tenant(db, None, True)
        uid = db.scalar(select(User.id).where(User.email == "admin@sreshta.local"))
        f = db.get(User, uid).firm_id
        c = Client(firm_id=f, name="Inch Mark Traders")
        db.add(c)
        db.flush()
        o = Org(firm_id=f, client_id=c.id, name="Inch Mark Traders (Zoho Books)")
        db.add(o)
        db.commit()
        oid, cid = o.id, c.id
    t = TestClient(app)
    h = {"Authorization": f"Bearer {t.post('/api/auth/login', json={'email': 'admin@sreshta.local', 'password': 'ChangeMe-2026!'}).json()['token']}"}
    chk = t.post(f"/api/clients/{cid}/books-files/check", data={"org_id": str(oid)}, files=[("files", ("Bill.csv", text.encode(), "text/csv"))],
                 headers=h)
    assert chk.status_code == 200, chk.text
    up = chk.json()["items"][0]["upload_id"]
    assert t.post(f"/api/clients/{cid}/books-files/confirm", json={"org_id": oid, "upload_ids": [up]}, headers=h).status_code == 200
    with session_factory()() as db:  # as kept by an older, wrong reading
        set_tenant(db, None, True)
        bf = db.scalar(select(BooksFile).where(BooksFile.org_id == oid))
        assert bf.data["reader"] == reg.READER
        bf.data = {"docs": []}  # no reader version: older than the current reader
        bf.count = 0
        db.commit()
    with session_factory()() as db:  # a run reads it again by itself
        set_tenant(db, None, True)
        files = reg.stored(db, oid)
        assert {d["number"]: d for d in files[0]["docs"]}["DSKA/0292"]["tax_total"] == 18293.64
        db.rollback()
    r = t.post(f"/api/orgs/{oid}/books-files/read-again", headers=h)
    assert r.status_code == 200 and r.json() == {"read": 1, "failed": []}
    with session_factory()() as db:
        set_tenant(db, None, True)
        bf = db.scalar(select(BooksFile).where(BooksFile.org_id == oid))
        assert bf.count == 41
        assert {d["number"]: d for d in bf.data["docs"]}["DSKA/0292"]["tax_total"] == 18293.64
        db.delete(bf)
        db.flush()
        for u in db.scalars(select(Upload).where(Upload.client_id == cid)):
            db.delete(u)
        db.delete(db.get(Org, oid))
        db.delete(db.get(Client, cid))
        db.commit()


def test_itc_ledger_account_transactions(tmp_path):
    from app.audit.recon import ledger_by_month

    # Zoho's Account Transactions report: an Account column, title rows above the headings
    head = ["Date", "Account", "Transaction Details", "Transaction Type", "Transaction#", "Reference#", "Debit", "Credit", "Amount"]
    rows = [["Neuron Techno Solutions"], ["Account Transactions"], ["From 01/04/2025 To 31/03/2026"], head,
            ["Opening Balance", None, None, None, None, None, 500, None, None],
            ["10/09/2025", "Input CGST", "Cloud Hosting Co", "Bill", "CH-1", "", 900, None, 900],
            ["31/10/2025", "Input CGST", "Rule 37 reversal", "Journal", "JV-12", "", None, 300, -300],
            ["31/10/2025", "Input SGST", "Rule 37 reversal", "Journal", "JV-12", "", None, 300, -300],
            ["31/10/2025", "Rent Expense", "Rent", "Journal", "JV-13", "", 1000, None, 1000],
            ["Total", None, None, None, None, None, 1900, 600, None]]
    r = reg.read_register(_xlsx(tmp_path / "Account Transactions.xlsx", rows))
    assert r["kind"] == reg.LEDGER and (r["date_from"], r["date_to"]) == ("2025-04-01", "2026-03-31")
    assert [(e["ledger"], e["head"], e["amount"]) for e in r["entries"]] == [("Input CGST", "cgst", 900), ("Input CGST", "cgst", -300),
                                                                             ("Input SGST", "sgst", -300)]
    assert "Rent Expense" in r["warnings"][0]
    move, other, listed = ledger_by_month(reg.ledger_entries([r]), date(2025, 4, 1), date(2026, 3, 31))
    assert move["2025-09"]["cgst"] == 900 and move["2025-10"]["cgst"] == -300 and other["2025-09"]["cgst"] == 0
    assert [(x["number"], x["amount"]) for x in listed] == [("JV-12", -300), ("JV-12", -300)]
    # Tally's ledger vouchers for one ledger: the ledger is named in the title
    t = [["Neuron Techno Solutions"], ["Input IGST"], ["Ledger Vouchers"], ["Date", "Particulars", "Vch Type", "Vch No.", "Debit", "Credit"],
         ["05-11-2025", "Metro Traders", "Purchase", "P-7", 1800, None], ["30-11-2025", "Rule 42 reversal", "Journal", "J-2", None, 180]]
    r2 = reg.read_register(_xlsx(tmp_path / "igst.xlsx", t))
    assert r2["kind"] == reg.LEDGER and [(e["ledger"], e["head"], e["type"], e["amount"]) for e in r2["entries"]] == [
        ("Input IGST", "igst", "Purchase", 1800), ("Input IGST", "igst", "Journal", -180)]


def test_itc_ledger_named_otherwise_and_mapping(tmp_path):
    from app.audit import itc_ledgers as il

    t = [["Neuron Techno Solutions"], ["CGST Receivable"], ["Ledger Vouchers"], ["Date", "Particulars", "Vch Type", "Vch No.", "Debit", "Credit"],
         ["05-11-2025", "Metro Traders", "Purchase", "P-7", 900, None]]
    r = reg.read_register(_xlsx(tmp_path / "cgst.xlsx", t))
    assert r["kind"] == reg.LEDGER and r["ledgers"] == ["CGST Receivable"] and r["entries"][0]["head"] is None
    fn = il.head_fn({"cgst": ["CGST Receivable"], "sgst": [], "igst": [], "cess": []})
    assert fn("cgst receivable") == "cgst" and fn("Input CGST") is None  # a mapping decides alone
    assert il.unmapped(["CGST Receivable", "Input IGST", "GST Payable", "Rent", "Deferred CGST", "CGST Cash Ledger"],
                       il.head_fn(None)) == ["CGST Receivable"]


def test_itc_ledger_setoff_journal_left_out(tmp_path):
    from app.audit import itc_ledgers as il

    head = ["Date", "Account", "Transaction Details", "Transaction Type", "Transaction#", "Debit", "Credit"]
    rows = [head, ["30/04/2025", "Input CGST", "Set-off Entry - Apr'25", "Journal", "J548", None, 1698282],
            ["30/04/2025", "Output CGST", "Set-off Entry - Apr'25", "Journal", "J548", 3696688, None],
            ["30/04/2025", "Input CGST", "Deferred Entry", "Journal", "J641", None, 27804],
            ["10/04/2025", "Input CGST", "Metro Traders", "Bill", "B-1", 900, None],
            # a re-claim that also credits an RCM output ledger: Dr Input stays
            ["30/04/2025", "Input CGST", "Deferred reversal Entry, RCM & Cash TDS", "Journal", "J547", 144652.93, None],
            ["30/04/2025", "CGST Cash Ledger", "Deferred reversal Entry, RCM & Cash TDS", "Journal", "J547", 404629, None],
            ["30/04/2025", "Output CGST RCM", "Deferred reversal Entry, RCM & Cash TDS", "Journal", "J547", None, 5000],
            # a credit to ITC in a journal that only debits the cash ledger is no set-off
            ["30/04/2025", "Input CGST", "Adjustment", "Journal", "J600", None, 100],
            ["30/04/2025", "CGST Cash Ledger", "Adjustment", "Journal", "J600", 100, None]]
    r = reg.read_register(_xlsx(tmp_path / "Account Transactions.xlsx", rows))
    got = [{**e, "head": il.head_fn(None)(e["ledger"])} for e in reg.ledger_entries([r])]
    kept, setoff = il.split_setoff(got, il.setoff_fn(None))
    assert [(e["number"], e["amount"]) for e in setoff] == [("J548", -1698282)]
    assert sorted((e["number"], e["amount"]) for e in kept) == [("B-1", 900), ("J547", 144652.93), ("J600", -100), ("J641", -27804)]
