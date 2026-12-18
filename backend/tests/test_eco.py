"""Marketplace sales: reading the reports through mappings, the sales batch, settlements and the Zoho entries per payout.
All data here is made up."""

import io
import time
from datetime import date
from decimal import Decimal

import openpyxl
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.sales import eco
from app.sales.eco_formats import preset
from app.sales.eco_read import EcoError
from tests.test_bills import PW

MTR_HEAD = ["Seller Gstin", "Invoice Number", "Invoice Date", "Transaction Type", "Order Id", "Shipment Item Id", "Quantity",
            "Hsn/sac", "Ship To State", "Invoice Amount", "Tax Exclusive Gross", "Total Tax Amount", "Cgst Rate", "Sgst Rate",
            "Igst Rate", "Cgst Tax", "Sgst Tax", "Igst Tax", "Tcs Igst Amount", "Credit Note No", "Credit Note Date"]


def mtr_csv() -> bytes:
    rows = [
        ["29AAKFP5555L1ZI", "IN-101", "01-04-2026 10:00:00", "Shipment", "403-1", "S1", 1, "9207", "KARNATAKA", 1180, 1000, 180,
         0.09, 0.09, 0, 90, 90, 0, 0, "", ""],
        ["29AAKFP5555L1ZI", "IN-102", "02-04-2026 10:00:00", "Shipment", "403-2", "S2", 1, "9207", "MAHARASHTRA", 590, 500, 90,
         0, 0, 0.18, 0, 0, 90, 5, "", ""],
        ["29AAKFP5555L1ZI", "IN-103", "02-04-2026 11:00:00", "Cancel", "403-3", "S3", 1, "9207", "KERALA", 0, 0, 0, 0, 0, 0.18,
         0, 0, 0, 0, "", ""],
        ["29AAKFP5555L1ZI", "IN-102", "09-04-2026 10:00:00", "Refund", "403-2", "S2", 1, "9207", "MAHARASHTRA", -590, -500, -90,
         0, 0, 0.18, 0, 0, -90, -5, "CN-7", "09-04-2026"],
        ["29AAKFP5555L1ZI", "IN-104", "10-04-2026 10:00:00", "Liquidations", "403-4", "S4", 1, "9207", "KARNATAKA", 118, 100, 18,
         0.09, 0.09, 0, 9, 9, 0, 0, "", ""],
    ]
    return ("\n".join(",".join(f'"{x}"' for x in r) for r in [MTR_HEAD] + rows)).encode()


def test_amazon_mtr(tmp_path):
    p = tmp_path / "mtr.csv"
    p.write_bytes(mtr_csv())
    assert eco.detect([p], {"amazon_mtr": preset("sales", "amazon_mtr")}) == "amazon_mtr"
    docs, info = eco.read_sales([p], preset("sales", "amazon_mtr"))
    by = {d.no: d for d in docs}
    assert set(by) == {"IN-101", "IN-102", "CN-7"}
    a, b, cn = by["IN-101"], by["IN-102"], by["CN-7"]
    assert a.doc_type == "invoice" and a.date == date(2026, 4, 1) and a.state == "29" and a.lines == {"18": Decimal("1000")}
    assert b.total == Decimal("590") and b.igst and b.tcs == Decimal("5") and b.order_ids == ["403-2"]
    assert cn.doc_type == "credit_note" and cn.original_no == "IN-102" and cn.total == Decimal("590") and cn.tcs == Decimal("5")
    # a row type nobody has named is left out and reported, never guessed
    assert info["unknown_types"] == {"Liquidations": 1}


def test_missing_columns_named(tmp_path):
    p = tmp_path / "x.csv"
    p.write_bytes(b"Invoice Number,Something\nA,1\n")
    try:
        eco.read_sales([p], preset("sales", "amazon_mtr"))
        raise AssertionError("should fail")
    except EcoError as e:
        assert "Tax Exclusive Gross" in str(e) or e.missing


def template_xlsx(invoices, cns=(), payments=()) -> bytes:
    from app.sales.eco_template import build_template

    wb = openpyxl.load_workbook(io.BytesIO(build_template()))
    for title, rows in (("Invoices", invoices), ("Credit notes", cns), ("Payments", payments)):
        ws = wb[title]
        head = [c.value for c in ws[1]]
        for r in rows:
            ws.append([r.get(h) for h in head])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def settlement_csv() -> bytes:
    """Amazon's transaction report: settlement S2's Transfer pays settlement S1 (fees of 100 and TCS 5, TDS 6)."""
    head = ["date/time", "settlement id", "type", "order id", "description", "product sales", "shipping credits", "gift wrap credits",
            "promotional rebates", "Total sales tax liable", "TCS-CGST", "TCS-SGST", "TCS-IGST", "TDS (Section 194-O)", "selling fees",
            "other", "total"]
    rows = [
        ["01 Apr 2026 10:00:00 UTC", "S1", "Order", "403-1", "x", 1000, 0, 0, 0, 180, 0, 0, 0, -6, -60, 0, 1114],
        ["02 Apr 2026 10:00:00 UTC", "S1", "Order", "403-2", "x", 500, 0, 0, 0, 90, 0, 0, -5, 0, -40, 0, 545],
        ["09 Apr 2026 10:00:00 UTC", "S1", "Refund", "403-2", "x", -500, 0, 0, 0, -90, 0, 0, 5, 0, 0, 0, -585],
        ["15 Apr 2026 10:00:00 UTC", "S2", "Transfer", "", "To account ending with: 1234", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, -1074],
    ]
    return ("\n".join(",".join(f'"{x}"' for x in r) for r in [head] + rows)).encode()


def test_amazon_payout(tmp_path):
    p = tmp_path / "tx.csv"
    p.write_bytes(settlement_csv())
    pays, info = eco.read_settlement([p], preset("settlement", "amazon_transactions"))
    (po,) = pays
    assert po.bank == Decimal("1074") and po.sales == Decimal("1770") and po.refunds == Decimal("590")
    assert po.tcs == Decimal("0") and po.tds == Decimal("6")
    # charges are what is left: value - TCS - TDS - net
    assert po.charges == Decimal("1180") - Decimal("6") - Decimal("1074")


# ---- API ------------------------------------------------------------------------------------------
def _wait(c, h, bid):
    for _ in range(300):
        b = c.get(f"/api/sales-batches/{bid}", headers=h).json()
        if b["status"] in ("ready", "failed"):
            return b
        time.sleep(0.1)
    return b


def test_template_batch_and_settlement():
    c = TestClient(app)
    h = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": "admin@sreshta.local", "password": PW}).json()["token"]}
    cid = c.post("/api/admin/clients", headers=h, json={"name": "Eco Test Traders", "gstin": "29AAKFE7777L1ZI"}).json()["id"]
    oid = c.post(f"/api/admin/clients/{cid}/orgs", headers=h, json={"name": "Eco Test (Zoho Books)"}).json()["id"]
    # settings: defaults, then the common B2C customer
    st = c.get(f"/api/orgs/{oid}/eco-settings", headers=h).json()
    assert st["settings"]["customer_mode"] == "marketplace" and st["b2c"]["Amazon"]["name"] == "Amazon B2C"
    r = c.put(f"/api/orgs/{oid}/eco-settings", headers=h, json={"customer_mode": "common", "common_name": "Online B2C"})
    assert r.status_code == 200 and r.json()["b2c"]["Flipkart"]["name"] == "Online B2C"
    assert c.put(f"/api/orgs/{oid}/eco-settings", headers=h, json={"customer_mode": "nope"}).status_code == 400
    assert c.get("/api/eco-template", headers=h).status_code == 200

    inv = [{"Invoice Number": "D-1", "Invoice Date": "01-04-2026", "Customer Name": "Ravi Traders", "Ship-to State": "Karnataka",
            "Taxable Value": 1000, "GST Rate %": 18, "CGST": 90, "SGST": 90, "Invoice Value": 1180},
           {"Invoice Number": "D-2", "Invoice Date": "02-04-2026", "Ship-to State": "Kerala", "Taxable Value": 500, "GST Rate %": 18,
            "IGST": 90, "Invoice Value": 590}]
    cns = [{"Credit Note Number": "DC-1", "Credit Note Date": "05-04-2026", "Original Invoice Number": "D-2", "Ship-to State": "Kerala",
            "Taxable Value": 100, "GST Rate %": 18, "IGST": 18, "Invoice Value": 118}]
    pays = [{"Payment Reference (UTR)": "UTR1", "Payment Date": "10-04-2026", "Invoice Number": "D-1",
             "Amount Settled Against Invoice": 1180, "TDS Deducted": 10, "Amount Received in Bank": 1150}]
    data = template_xlsx(inv, cns, pays)
    x = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    r = c.post(f"/api/clients/{cid}/eco/inspect", headers=h, data={"org_id": str(oid), "kind": "sales"},
               files=[("files", ("sales.xlsx", data, x))])
    assert r.status_code == 200, r.text
    ins = r.json()
    assert ins["format_key"] == "template_sales" and ins["summary"]["invoices"] == 2 and ins["summary"]["credit_notes"] == 1, ins
    r = c.post(f"/api/clients/{cid}/eco/sales-batches", headers=h,
               json={"org_id": oid, "upload_ids": ins["upload_ids"], "format_key": "template_sales"})
    assert r.status_code == 200, r.text
    b = _wait(c, h, r.json()["id"])
    assert b["status"] == "ready", b
    rv = c.get(f"/api/sales-batches/{b['id']}/review", headers=h).json()
    by = {i["invoice_no"]: i for i in rv["invoices"]}
    assert by["D-1"]["customer_name"] == "Ravi Traders" and by["D-1"]["inter_state"] is False
    assert by["D-2"]["customer_name"] == "Online B2C" and by["D-2"]["inter_state"] is True and by["D-2"]["place_of_supply"] == "32"
    assert by["DC-1"]["doc_type"] == "credit_note" and by["DC-1"]["ref_invoice_no"] == "D-2" and by["DC-1"]["total"] == "118.00"
    # a column the template doesn't know: the columns come back for mapping
    r = c.post(f"/api/clients/{cid}/eco/inspect", headers=h, data={"org_id": str(oid), "kind": "sales"},
               files=[("files", ("odd.csv", b"Bill,Amt\nA,1\n", "text/csv"))])
    assert r.json()["format_key"] is None and r.json()["tables"]
    # the same workbook's Payments tab as a settlement
    r = c.post(f"/api/clients/{cid}/eco/inspect", headers=h, data={"org_id": str(oid), "kind": "settlement"},
               files=[("files", ("sales.xlsx", data, x))])
    ins = r.json()
    assert ins["format_key"] == "template_payments", ins
    r = c.post(f"/api/clients/{cid}/eco/settlements", headers=h,
               json={"org_id": oid, "upload_ids": ins["upload_ids"], "format_key": "template_payments"})
    assert r.status_code == 200, r.text
    s = c.get(f"/api/eco-settlements/{r.json()['id']}", headers=h).json()
    (p,) = s["payouts"]
    assert (p["ref"], p["bank"], p["sales"], p["tds"], p["charges"]) == ("UTR1", "1150.00", "1180.00", "10.00", "20.00"), p
    assert any("bank account" in x for x in p["problems"]) and p["orders_found"] == 1
    # reading the same payouts again sets them aside
    r2 = c.post(f"/api/clients/{cid}/eco/settlements", headers=h,
                json={"org_id": oid, "upload_ids": ins["upload_ids"], "format_key": "template_payments"}).json()
    (p2,) = c.get(f"/api/eco-settlements/{r2['id']}", headers=h).json()["payouts"]
    assert p2["status"] == "skipped" and p2["duplicate_of"] == p["id"]
    tf = c.get(f"/api/eco-settlements/{r2['id']}/to-fix", headers=h)
    assert tf.status_code == 200 and tf.json()["payouts"] == 1, tf.text
    again = c.post(f"/api/eco-settlements/{r2['id']}/read-again", headers=h, json={})
    assert again.status_code == 200, again.text
    assert len(c.get(f"/api/eco-settlements/{r2['id']}", headers=h).json()["payouts"]) == 1
    assert c.delete(f"/api/eco-settlements/{r2['id']}", headers=h).json() == {"ok": True}


def test_payout_plan():
    """The four Zoho entries of one payout, against made-up open documents."""
    from app.core.db import session_factory, set_tenant
    from app.models import Client, Customer, DepositAccount, EcoPayout, EcoSettlement, LedgerAccount, Org, SalesBatch, SalesInvoice, User, Vendor
    from app.sales import eco_service as es

    with session_factory()() as db:
        set_tenant(db, None, True)
        o = db.scalar(select(Org).join(Client, Client.id == Org.client_id).where(Client.name == "Eco Test Traders"))
        f = o.firm_id
        bank = DepositAccount(firm_id=f, org_id=o.id, name="Eco Bank", external_account_id="B1")
        tcs = LedgerAccount(firm_id=f, org_id=o.id, name="TCS receivable", account_type="other current asset", external_account_id="A1")
        tds = LedgerAccount(firm_id=f, org_id=o.id, name="TDS receivable", account_type="other current asset", external_account_id="A2")
        v = Vendor(firm_id=f, org_id=o.id, name="Amazon Seller Services", external_contact_id="V1")
        cu = Customer(firm_id=f, org_id=o.id, name="Online B2C", external_contact_id="C1")
        db.add_all([bank, tcs, tds, v, cu])
        db.flush()
        es.save_settings(db, o, {"customer_mode": "common", "common_name": "Online B2C", "vendors": {"Amazon": v.id},
                                 "tcs_account_id": tcs.id, "tds_account_id": tds.id, "apply_bills": True})
        uid = db.scalar(select(User.id).where(User.email == "admin@sreshta.local"))
        sb = SalesBatch(firm_id=f, client_id=o.client_id, org_id=o.id, name="t", status="ready", source="eco", created_by=uid)
        db.add(sb)
        db.flush()
        for no, typ, orig in (("AZ-1", "invoice", None), ("AZ-2", "invoice", None), ("AZ-CN", "credit_note", "AZ-2")):
            db.add(SalesInvoice(firm_id=f, client_id=o.client_id, org_id=o.id, batch_id=sb.id, source="eco", filename=no, invoice_no=no, doc_type=typ,
                                ref_invoice_no=orig, order_id={"AZ-1": "O1"}.get(no, "O2"), marketplace="Amazon", status="posted",
                                extracted={"order_ids": [{"AZ-1": "O1"}.get(no, "O2")]}))
        s = EcoSettlement(firm_id=f, client_id=o.client_id, org_id=o.id, marketplace="Amazon", format_key="amazon_transactions",
                          name="t", bank_account_id=bank.id, upload_ids=[],
                          created_by=db.scalar(select(User.id).where(User.email == "admin@sreshta.local")))
        db.add(s)
        db.flush()
        p = EcoPayout(firm_id=f, org_id=o.id, settlement_id=s.id, ref="T-1", date=date(2026, 4, 15), bank=Decimal("1074"),
                      sales=Decimal("1770"), refunds=Decimal("590"), tcs=Decimal("0"), tds=Decimal("6"), charges=Decimal("100"),
                      orders=[{"order_id": "O1", "value": "1180", "tds": "6"}, {"order_id": "O2", "value": "590"}, {"order_id": "O2", "value": "-590"}],
                      others=[], problems=[], status="approved")
        db.add(p)
        db.flush()
        live = es.Live(
            invoices={"AZ1": {"invoice_id": "I1", "customer_id": "C1", "balance": Decimal("1180"), "number": "AZ-1"},
                      "AZ2": {"invoice_id": "I2", "customer_id": "C1", "balance": Decimal("590"), "number": "AZ-2"}},
            credits={"AZCN": {"creditnote_id": "CN1", "customer_id": "C1", "balance": Decimal("590")}},
            bills=[{"bill_id": "BL1", "number": "F-1", "date": "2026-04-01", "balance": Decimal("60")},
                   {"bill_id": "BL2", "number": "F-2", "date": "2026-04-05", "balance": Decimal("500")}])
        items = es.payout_plan(db, s, [p], live)
        got = {i.action.split(":")[0]: i for i in items}
        assert all(not i.problem for i in items), [(i.action, i.problem) for i in items]
        pay = got["payment"]
        # the full invoice value; TDS and TCS are the firm's to book from 26AS and GSTR-2B
        assert pay.path == "/customerpayments" and pay.body["amount"] == 1180.0 and pay.body["account_id"] == "B1"
        assert pay.body["invoices"] == [{"invoice_id": "I1", "amount_applied": 1180.0}]
        cn = got["cn"]
        assert cn.path == "/creditnotes/CN1/invoices" and cn.body == {"invoices": [{"invoice_id": "I2", "amount_applied": 590.0}]}
        assert "journal" not in got  # TCS and TDS are never posted
        # fees, TCS and TDS are the firm's to book: only the receipt and the credit note are posted
        assert set(got) == {"payment", "cn"}
        # the clearing account keeps the TDS (6) until the firm books it from 26AS
        assert Decimal("1180") - Decimal("100") - Decimal("6") == p.bank
        db.rollback()


def test_settlement_account_entries():
    """Section 5, per marketplace and off by default: payout transfers to the bank, bills paid from the settlement account
    on their dates, each ended month's TDS / TCS at the rates on net taxable value, and unmatched money left there."""
    from app.core.db import session_factory, set_tenant
    from app.models import Client, Customer, DepositAccount, EcoPayout, EcoSettlement, LedgerAccount, Org, SalesBatch, SalesInvoice, User, Vendor
    from app.sales import eco_service as es

    with session_factory()() as db:
        set_tenant(db, None, True)
        o = db.scalar(select(Org).join(Client, Client.id == Org.client_id).where(Client.name == "Eco Test Traders"))
        f = o.firm_id
        clearing = DepositAccount(firm_id=f, org_id=o.id, name="Flipkart clearing", external_account_id="S1")
        hdfc = DepositAccount(firm_id=f, org_id=o.id, name="HDFC", external_account_id="H1")
        tcs = LedgerAccount(firm_id=f, org_id=o.id, name="TCS receivable", account_type="other current asset", external_account_id="A1")
        tds = LedgerAccount(firm_id=f, org_id=o.id, name="TDS receivable", account_type="other current asset", external_account_id="A2")
        v = Vendor(firm_id=f, org_id=o.id, name="Flipkart Internet", external_contact_id="V9")
        cu = Customer(firm_id=f, org_id=o.id, name="Flipkart B2C", external_contact_id="C9")
        db.add_all([clearing, hdfc, tcs, tds, v, cu])
        db.flush()
        base = {"vendors": {"Flipkart": v.id}, "tcs_account_id": tcs.id, "tds_account_id": tds.id, "apply_bills": True}
        es.save_settings(db, o, base)
        uid = db.scalar(select(User.id).where(User.email == "admin@sreshta.local"))
        sb = SalesBatch(firm_id=f, client_id=o.client_id, org_id=o.id, name="t", status="ready", source="eco", created_by=uid)
        db.add(sb)
        db.flush()
        for no, typ, taxable, d in (("FK-1", "invoice", "1000", date(2026, 5, 3)), ("FK-2", "invoice", "2000", date(2026, 5, 9)),
                                    ("FK-CN", "credit_note", "500", date(2026, 5, 20)), ("FK-3", "invoice", "800", date(2026, 6, 2))):
            db.add(SalesInvoice(firm_id=f, client_id=o.client_id, org_id=o.id, batch_id=sb.id, source="eco", filename=no, invoice_no=no,
                                doc_type=typ, invoice_date=d, order_id="F" + no, marketplace="Flipkart", status="posted",
                                extracted={"order_ids": ["F" + no], "taxable": taxable, "tcs": str(Decimal(taxable) / 200),
                                           "tds": str(Decimal(taxable) / 1000)}))
        s = EcoSettlement(firm_id=f, client_id=o.client_id, org_id=o.id, marketplace="Flipkart", format_key="flipkart_settlement",
                          name="t", bank_account_id=clearing.id, upload_ids=[], created_by=uid)
        db.add(s)
        db.flush()
        p = EcoPayout(firm_id=f, org_id=o.id, settlement_id=s.id, ref="NEFT-9", date=date(2026, 5, 25), bank=Decimal("1300"),
                      sales=Decimal("1600"), refunds=Decimal("0"), tcs=Decimal("0"), tds=Decimal("0"), charges=Decimal("300"),
                      orders=[{"order_id": "FFK-1", "value": "1180"}, {"order_id": "ZZ-unknown", "value": "420"}],
                      others=[], problems=[], status="approved")
        db.add(p)
        db.flush()

        def live():
            return es.Live(invoices={"FK1": {"invoice_id": "I9", "customer_id": "C9", "balance": Decimal("1180"), "number": "FK-1",
                                             "date": None}},
                           credits={}, bills=[{"bill_id": "BL9", "number": "FKB-1", "date": "2026-05-10", "balance": Decimal("300")},
                                              {"bill_id": "BL10", "number": "FKB-2", "date": "2026-06-30", "balance": Decimal("90")}])

        # off by default: only the receipt, as before
        items = es.payout_plan(db, s, [p], live()) + es.settlement_extras(db, s, [p], live(), today=date(2026, 7, 1))
        assert {i.action.split(":")[0] for i in items} == {"payment"}
        assert items[0].body["amount"] == 1600.0 and items[0].body["account_id"] == "S1"
        # switched on for Flipkart
        es.save_settings(db, o, {**base, "settlement": {"Flipkart": {"transfers": True, "payout_bank_id": hdfc.id, "fee_bills": True,
                                                                      "tds_tcs": True, "tds_tcs_entry": "transfer"}}})
        items = es.payout_plan(db, s, [p], live(), "leave") + es.settlement_extras(db, s, [p], live(), today=date(2026, 7, 1))
        assert all(not i.problem for i in items), [(i.action, i.problem) for i in items]
        got = {i.action: i for i in items}
        pay = next(i for a, i in got.items() if a.startswith("payment"))
        # money matched to no invoice stays in the settlement account: no advance
        assert pay.body["amount"] == 1180.0 and pay.extra["left_in_settlement"] == "420"
        tr = got["transfer"]
        assert tr.path == "/banktransactions" and tr.body["transaction_type"] == "transfer_fund"
        assert (tr.body["from_account_id"], tr.body["to_account_id"], tr.body["amount"]) == ("S1", "H1", 1300.0)
        # the bill dated after the last payout waits; the other is paid from the settlement account on its own date
        assert "billpay:BL10" not in got
        bp = got["billpay:BL9"]
        assert bp.body["paid_through_account_id"] == "S1" and bp.body["date"] == "2026-05-10"
        assert bp.body["bills"] == [{"bill_id": "BL9", "amount_applied": 300.0}]
        # May has ended: net taxable 1000 + 2000 - 500 = 2500 -> TCS 0.5% 12.50, TDS 0.1% 2.50, dated the month end
        tc = next(i for a, i in got.items() if a.startswith("tcs:Flipkart:2026-05"))
        td = next(i for a, i in got.items() if a.startswith("tds:Flipkart:2026-05"))
        assert tc.body["amount"] == 12.5 and tc.body["to_account_id"] == "A1" and tc.body["date"] == "2026-05-31"
        assert td.body["amount"] == 2.5 and td.body["to_account_id"] == "A2"
        assert tc.extra["report"] == "12.50"
        # June is not in this settlement's payouts
        assert not any(a.startswith("tcs:Flipkart:2026-06") for a in got)
        # a month not yet ended is left for later
        later = es.settlement_extras(db, s, [p], live(), today=date(2026, 5, 31))
        assert not any(i.action.startswith("tcs") for i in later)
        # journals instead of transfers
        es.save_settings(db, o, {**base, "settlement": {"Flipkart": {"tds_tcs": True, "tds_tcs_entry": "journal"}}})
        j = next(i for i in es.settlement_extras(db, s, [p], live(), today=date(2026, 7, 1)) if i.action.startswith("tcs"))
        assert j.path == "/journals" and [(x["account_id"], x["debit_or_credit"]) for x in j.body["line_items"]] == [("A1", "debit"), ("S1", "credit")]
        # books locked: nothing dated on or before the lock date
        es.save_settings(db, o, {**base, "lock_date": "2026-05-31", "settlement": {"Flipkart": {"tds_tcs": True, "fee_bills": True}}})
        assert all(i.problem for i in es.settlement_extras(db, s, [p], live(), today=date(2026, 7, 1)))
        db.rollback()


def test_seller_gstin_must_be_the_companys():
    """A report sold under another GSTIN is refused; another registration of the same company can be added."""
    c = TestClient(app)
    h = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": "admin@sreshta.local", "password": PW}).json()["token"]}
    cid = c.post("/api/admin/clients", headers=h, json={"name": "Gst Check Traders", "gstin": "29AAKFG8888L1ZI"}).json()["id"]
    oid = c.post(f"/api/admin/clients/{cid}/orgs", headers=h, json={"name": "Gst Check (Zoho Books)"}).json()["id"]
    x = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    row = {"Invoice Date": "01-04-2026", "Ship-to State": "Karnataka", "Taxable Value": 1000, "GST Rate %": 18, "CGST": 90, "SGST": 90,
           "Invoice Value": 1180}
    other = template_xlsx([{**row, "Invoice Number": "G-1", "Seller GSTIN": "29AAAAA1111A1Z5"}])
    ins = c.post(f"/api/clients/{cid}/eco/inspect", headers=h, data={"org_id": str(oid), "kind": "sales"},
                 files=[("files", ("s.xlsx", other, x))]).json()
    assert "isn't this company's" in ins["summary"]["sellers"]["29AAAAA1111A1Z5"]["problem"], ins
    r = c.post(f"/api/clients/{cid}/eco/sales-batches", headers=h, json={"org_id": oid, "upload_ids": ins["upload_ids"], "format_key": "template_sales"})
    assert r.status_code == 400 and "isn't this company's" in r.json()["detail"]
    # the company's own registration in Maharashtra: refused until added, then fine
    mh = "27AAKFG8888L1ZE"
    mixed = template_xlsx([{**row, "Invoice Number": "G-2", "Seller GSTIN": "29AAKFG8888L1ZI"},
                           {**row, "Invoice Number": "G-3", "Seller GSTIN": mh, "Ship-to State": "Maharashtra", "CGST": 0, "SGST": 0}])
    ins = c.post(f"/api/clients/{cid}/eco/inspect", headers=h, data={"org_id": str(oid), "kind": "sales"},
                 files=[("files", ("m.xlsx", mixed, x))]).json()
    assert ins["summary"]["sellers"]["29AAKFG8888L1ZI"]["problem"] is None
    assert "state 27" in ins["summary"]["sellers"][mh]["problem"]
    b = _wait(c, h, c.post(f"/api/clients/{cid}/eco/sales-batches", headers=h,
                           json={"org_id": oid, "upload_ids": ins["upload_ids"], "format_key": "template_sales"}).json()["id"])
    by = {i["invoice_no"]: i for i in c.get(f"/api/sales-batches/{b['id']}/review", headers=h).json()["invoices"]}
    assert any("state 27" in p for p in by["G-3"]["problems"]) and not any("GSTIN" in p for p in by["G-2"]["problems"])
    assert by["G-3"]["inter_state"] is False  # Maharashtra to Maharashtra, from the Maharashtra registration
    assert c.put(f"/api/orgs/{oid}/eco-settings", headers=h, json={"gstins": ["29AAAAA1111A1Z5"]}).status_code == 400
    assert c.put(f"/api/orgs/{oid}/eco-settings", headers=h, json={"gstins": [mh]}).status_code == 200
    by = {i["invoice_no"]: i for i in c.get(f"/api/sales-batches/{b['id']}/review", headers=h).json()["invoices"]}
    assert not any("GSTIN" in p for p in by["G-3"]["problems"])


def test_locations_and_batch_excel():
    """One Zoho org with several GSTINs: each document goes under its GSTIN's Zoho location; the payout's receipt is
    split per location. The batch downloads as Excel with each document's status."""
    from app.core.db import session_factory, set_tenant
    from app.models import Client, Customer, DepositAccount, EcoPayout, EcoSettlement, LedgerAccount, Org, SalesBatch, SalesInvoice, User
    from app.export import sales_batch
    from app.sales import eco_service as es
    from app.zoho import post as zp

    ka, mh = "29AAKFL7777L1ZD", "27AAKFL7777L1ZH"
    with session_factory()() as db:
        set_tenant(db, None, True)
        uid = db.scalar(select(User.id).where(User.email == "admin@sreshta.local"))
        f = db.get(User, uid).firm_id
        c = Client(firm_id=f, name="Loc Traders", gstin=ka)
        db.add(c)
        db.flush()
        o = Org(firm_id=f, client_id=c.id, name="Loc Traders (Zoho Books)",
                locations=[{"location_id": "L-HO", "name": "Head Office", "is_primary": True, "gstin": ka},
                           {"location_id": "L-MH", "name": "Bhiwandi", "is_primary": False, "gstin": None}])
        db.add(o)
        db.flush()
        bank = DepositAccount(firm_id=f, org_id=o.id, name="Bank", external_account_id="B1")
        cu = Customer(firm_id=f, org_id=o.id, name="Online B2C", external_contact_id="C1")
        inc = LedgerAccount(firm_id=f, org_id=o.id, name="Sales", account_type="income", external_account_id="S1")
        db.add_all([bank, cu, inc])
        db.flush()
        es.save_settings(db, o, {"customer_mode": "common", "common_name": "Online B2C", "gstins": [mh], "vendors": {}})
        sb = SalesBatch(firm_id=f, client_id=c.id, org_id=o.id, name="Loc April", status="ready", source="eco", created_by=uid)
        db.add(sb)
        db.flush()
        invs = {}
        for no, g, st, pos in (("K-1", ka, "approved", "29"), ("M-1", mh, "approved", "27"), ("M-2", mh, "skipped", "27")):
            invs[no] = SalesInvoice(firm_id=f, client_id=c.id, org_id=o.id, batch_id=sb.id, source="eco", filename=no, invoice_no=no,
                                    invoice_date=date(2026, 4, 2), doc_type="invoice", order_id=f"O-{no}", marketplace="Amazon", status=st,
                                    place_of_supply=pos, customer_id=cu.id, account_id=inc.id, total=Decimal("118"),
                                    lines=[{"taxable": "100", "rate": "18"}], notes="Wrong file" if st == "skipped" else None,
                                    extracted={"order_ids": [f"O-{no}"], "seller_gstin": g})
            db.add(invs[no])
        db.flush()
        taxes = {("intra", Decimal("18")): "T18"}
        # the Maharashtra GSTIN has no location tied yet: held with a reason; the main GSTIN goes to its location
        plan = {i.label.split(" ")[0]: i for i in zp.invoice_plan(db, [invs["K-1"], invs["M-1"]], taxes)}
        assert plan["K-1"].body["location_id"] == "L-HO" and not plan["K-1"].problem
        assert "pick its Zoho location" in plan["M-1"].problem
        o.gst_locations = {mh: "L-MH"}
        db.flush()
        plan = {i.label.split(" ")[0]: i for i in zp.invoice_plan(db, [invs["K-1"], invs["M-1"]], taxes)}
        assert plan["M-1"].body.get("location_id") == "L-MH" and not plan["M-1"].problem, (plan["M-1"].problem, plan["M-1"].body, o.gst_locations)
        # the payout: one receipt per location
        s = EcoSettlement(firm_id=f, client_id=c.id, org_id=o.id, marketplace="Amazon", format_key="amazon_transactions", name="t",
                          bank_account_id=bank.id, upload_ids=[], created_by=uid)
        db.add(s)
        db.flush()
        p = EcoPayout(firm_id=f, org_id=o.id, settlement_id=s.id, ref="P-1", date=date(2026, 4, 20), bank=Decimal("236"),
                      sales=Decimal("236"), refunds=Decimal("0"), tcs=Decimal("0"), tds=Decimal("0"), charges=Decimal("0"),
                      orders=[{"order_id": "O-K-1", "value": "118"}, {"order_id": "O-M-1", "value": "118"}], others=[], problems=[],
                      status="approved")
        db.add(p)
        db.flush()
        live = es.Live(invoices={"K1": {"invoice_id": "IK", "customer_id": "C1", "balance": Decimal("118"), "number": "K-1"},
                                 "M1": {"invoice_id": "IM", "customer_id": "C1", "balance": Decimal("118"), "number": "M-1"}},
                       credits={}, bills=[])
        pays = [i for i in es.payout_plan(db, s, [p], live) if i.action.startswith("payment")]
        assert sorted((i.body["location_id"], i.body["amount"], i.body["invoices"][0]["invoice_id"]) for i in pays) == \
            [("L-HO", 118.0, "IK"), ("L-MH", 118.0, "IM")]
        assert len({i.action for i in pays}) == 2 and all(len(i.action) <= 40 for i in pays)
        # Excel
        wb = openpyxl.load_workbook(io.BytesIO(sales_batch.build(db, sb)))
        assert wb.sheetnames == ["Summary", "File check", "By GST rate", "By HSN", "By state", "Lines", "Dry run", "Invoices", "Credit notes"]
        ws = wb["Invoices"]
        head = [x.value for x in ws[1]]
        rows = {r[1]: dict(zip(head, r)) for r in ws.iter_rows(min_row=2, values_only=True)}
        assert rows["K-1"]["Status"] == "Approved" and rows["K-1"]["Seller GSTIN"] == ka and rows["K-1"]["Report total"] == 118
        assert rows["M-2"]["Status"] == "Skipped (rejected)" and "Wrong file" in rows["M-2"]["Why held / skipped"]
        db.rollback()


def test_ecommerce_operator():
    """The operator a marketplace document goes under: the report's operator GSTIN, else the marketplace's operator
    in the seller's state. Direct sales need none."""
    from types import SimpleNamespace as NS

    from app.zoho.post import operator_for

    ops = [{"id": "1", "name": "Amazon-KA", "gstin": "29AAICA3918J1CP"}, {"id": "2", "name": "Amazon-TG", "gstin": "36AAICA3918J1CU"},
           {"id": "3", "name": "Myntra-KA", "gstin": "29AAECM9636P1CU"}]
    inv = lambda mp, **ex: NS(source="eco", marketplace=mp, client_id=0, extracted=ex)  # noqa: E731

    class Db:
        def get(self, *_):
            return NS(gstin="29AAKFG8888L1ZI")

    db = Db()
    assert operator_for(db, inv("Amazon", seller_gstin="36AAKFG8888L1ZE"), ops)[0]["id"] == "2"
    assert operator_for(db, inv("Amazon"), ops)[0]["id"] == "1"  # the company's own state
    assert operator_for(db, inv("Myntra", eco_gstin="29AAECM9636P1CU"), ops)[0]["id"] == "3"
    assert "no Flipkart operator" in operator_for(db, inv("Flipkart"), ops)[1]
    assert "no Amazon operator" in operator_for(db, inv("Amazon", seller_gstin="27AAKFG8888L1ZE"), ops)[1]
    assert operator_for(db, inv("Direct"), ops) == (None, None)
    assert operator_for(db, inv("Amazon"), None) == (None, None)


def test_lock_and_delete_batch():
    c = TestClient(app)
    h = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": "admin@sreshta.local", "password": PW}).json()["token"]}
    cid = c.post("/api/admin/clients", headers=h, json={"name": "Lock Test Traders", "gstin": "29AAKFL9999L1ZI"}).json()["id"]
    oid = c.post(f"/api/admin/clients/{cid}/orgs", headers=h, json={"name": "Lock Test (Zoho Books)"}).json()["id"]
    x = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    data = template_xlsx([{"Invoice Number": "L-1", "Invoice Date": "01-04-2026", "Ship-to State": "Karnataka", "Taxable Value": 100,
                           "GST Rate %": 18, "CGST": 9, "SGST": 9, "Invoice Value": 118}])
    ins = c.post(f"/api/clients/{cid}/eco/inspect", headers=h, data={"org_id": str(oid), "kind": "sales"},
                 files=[("files", ("l.xlsx", data, x))]).json()
    b = _wait(c, h, c.post(f"/api/clients/{cid}/eco/sales-batches", headers=h,
                           json={"org_id": oid, "upload_ids": ins["upload_ids"], "format_key": "template_sales"}).json()["id"])
    assert c.post(f"/api/sales-batches/{b['id']}/lock", headers=h).json()["locked"]["by"] == "admin@sreshta.local"
    r = c.delete(f"/api/sales-batches/{b['id']}", headers=h)
    assert r.status_code == 409 and "locked" in r.json()["detail"]
    (inv,) = c.get(f"/api/sales-batches/{b['id']}/review", headers=h).json()["invoices"]
    assert c.delete(f"/api/sales-invoices/{inv['id']}", headers=h).status_code == 409
    assert c.post(f"/api/sales-batches/{b['id']}/unlock", headers=h).json()["locked"] is None
    assert c.delete(f"/api/sales-batches/{b['id']}", headers=h).json() == {"ok": True, "deleted": 1}
    assert c.get(f"/api/sales-batches/{b['id']}", headers=h).status_code == 404


def test_zoho_check_marketplace(monkeypatch):
    """Already in Zoho only when the customer, number and date match; a number from last year is a clash; a credit
    note is already in Zoho by its reference, customer, original invoice and total; a refund on a paid invoice is held."""
    from types import SimpleNamespace as NS

    from app.models import SalesInvoice
    from app.sales import eco_service as es
    from app.zoho import connection

    zinv = [{"invoice_id": "1", "invoice_number": "IN-1", "date": "2026-07-01", "customer_name": "Amazon B2C", "total": 118, "balance": 0},
            {"invoice_id": "2", "invoice_number": "IN-2", "date": "2026-07-02", "customer_name": "Amazon B2C", "total": 236, "balance": 236},
            {"invoice_id": "9", "invoice_number": "IN-3", "date": "2026-02-13", "customer_name": "Vishal Industries", "total": 489, "balance": 489}]
    zcn = [{"creditnote_id": "c1", "creditnote_number": "CN-00103", "reference_number": "Amazon C-1", "customer_name": "Amazon B2C",
            "total": 118, "applied_invoices": "IN-1", "status": "closed", "date": "2026-07-05"}]

    class Z:
        def get_all(self, path, key, **kw):
            return [r for r in zinv if kw["date_start"] <= r["date"] <= kw["date_end"]]

        def get(self, path, **kw):
            if path.startswith("/invoices/"):
                return {"invoice": {"place_of_supply": "KA" if path.endswith("/2") else "MH"}}
            if path == "/invoices":
                return {"invoices": [r for r in zinv if r["invoice_number"] == kw["invoice_number"]]}
            return {"creditnotes": [r for r in zcn if r["reference_number"] == kw["reference_number"]]}

    monkeypatch.setattr(connection, "client_for", lambda db, org: Z())
    mk = lambda no, d, total, typ="invoice", orig=None: SalesInvoice(  # noqa: E731
        invoice_no=no, invoice_date=date.fromisoformat(d), total=Decimal(total), doc_type=typ, ref_invoice_no=orig, status="draft",
        customer_name="Amazon B2C", extracted={"seller_gstin": "29AAIFO6014C1ZG"}, warnings=[], org_id=1, place_of_supply="27")
    same, clash, new = mk("IN-1", "2026-07-01", "118"), mk("IN-3", "2026-07-01", "2862"), mk("IN-4", "2026-07-03", "50")
    cn_in, cn_paid, cn_open = (mk("C-1", "2026-07-05", "118", "credit_note", "IN-1"), mk("C-2", "2026-07-06", "118", "credit_note", "IN-1"),
                               mk("C-3", "2026-07-06", "100", "credit_note", "IN-2"))
    b = NS(org_id=1, stats={}, id=0)
    es.zoho_check(NS(flush=lambda: None, scalars=lambda q: [], scalar=lambda q: None), b, [same, clash, new, cn_in, cn_paid, cn_open], "Amazon")
    assert same.status == "skipped" and same.extracted["in_zoho"]["invoice_id"] == "1"
    assert clash.status == "draft" and es.zoho_problems(clash) == ["Number clash: Zoho invoice IN-3 dated 2026-02-13 for Vishal Industries"]
    assert new.status == "draft" and es.zoho_problems(new) == []
    assert cn_in.status == "skipped" and "CN-00103" in cn_in.warnings[0]
    assert es.zoho_problems(cn_paid) == ["Original invoice already paid: needs decision"]
    assert cn_open.extracted["original_zoho"]["invoice_id"] == "2"
    assert es.zoho_problems(cn_open) == [] and cn_open.place_of_supply == "29" and "the original invoice IN-2's" in cn_open.warnings[-1]
    assert (b.stats["in_zoho"], b.stats["number_clash"], b.stats["credit_notes_in_zoho"], b.stats["original_paid"]) == (1, 1, 1, 1)


def test_inclusive_lines_match_the_report_total():
    from types import SimpleNamespace as NS

    from app.zoho.post import _gross_lines

    inv = NS(lines=[{"taxable": "100.00", "rate": "18"}, {"taxable": "33.33", "rate": "5"}], total=Decimal("153.00"))
    g = _gross_lines(inv)
    assert sum(g) == Decimal("153.00") and g[0] == Decimal("118.00")


def test_zoho_item_of_a_line(monkeypatch):
    """A line's Zoho item: the SKU's mapping, else the item with that SKU or name, else the default item; none -> held."""
    from types import SimpleNamespace as NS

    from app.sales import eco_service
    from app.sales.eco import sku_of
    from app.zoho.post import item_for

    assert sku_of('"""SKU:ONEKBHSC14"""') == "ONEKBHSC14" and sku_of("25-MQP4-RNAI") == "25-MQP4-RNAI" and sku_of("") is None
    cfg = {"item_map": {"S-1": "Bond Repair Routine"}, "default_item": None}
    monkeypatch.setattr(eco_service, "settings", lambda db, org: cfg)
    zi = [{"id": "1", "name": "Sales", "sku": ""}, {"id": "2", "name": "Bond Repair Routine", "sku": ""},
          {"id": "3", "name": "Serum", "sku": "S-3"}]
    inv, acc = NS(org_id=1), NS(name="Sales")
    pick = lambda **ln: item_for(None, inv, ln, zi, acc)  # noqa: E731
    assert pick(sku="S-1")[0]["id"] == "2" and pick(sku="s-3")[0]["id"] == "3"
    assert pick(sku="X", name="Serum")[0]["id"] == "3" and pick(sku="X", name="Other")[0]["id"] == "1"
    cfg["default_item"] = "Nope"
    assert pick(sku="X")[0] is None and "No Zoho item for SKU X" in pick(sku="X")[1]


def test_mark_open_once():
    """Posted invoices are marked sent and credit notes open in Zoho, once each; a credit note already closed counts as done."""
    from types import SimpleNamespace as NS

    from app.zoho import post as zp
    from app.zoho.client import ZohoError

    calls = []

    class Z:
        def post(self, path, body):
            calls.append(path)
            if "creditnotes" in path:
                raise ZohoError("Status can't be changed", 400, 1)
            return {"message": "Invoice status has been changed to Sent."}

        def get(self, path):
            return {"creditnote": {"status": "closed"}}

    from app.core.db import session_factory, set_tenant
    from app.models import Client, Org, User

    with session_factory()() as db:
        set_tenant(db, None, True)
        o = db.scalar(select(Org).join(Client, Client.id == Org.client_id).where(Client.name == "Eco Test Traders"))
        f, c = o.firm_id, NS(id=o.client_id)
        u = db.scalars(select(User)).first()
        posts = [NS(action="invoice", zoho_id="Z1", entity_type="sales_invoice", entity_id=901, response={"number": "IN-1"}),
                 NS(action="creditnote", zoho_id="Z2", entity_type="sales_invoice", entity_id=902, response={})]
        orig = zp._commit
        zp._commit = lambda db, firm, platform: db.flush()
        try:
            r = zp.mark_open(db, Z(), posts, user=u, client_id=c.id, org_id=o.id, firm_id=f, platform=True)
            assert [x["result"] for x in r] == ["sent", "sent"] and calls == ["/invoices/Z1/status/sent", "/creditnotes/Z2/status/open"]
            assert zp.mark_open(db, Z(), posts, user=u, client_id=c.id, org_id=o.id, firm_id=f, platform=True) == [] and len(calls) == 2
        finally:
            zp._commit = orig
        db.rollback()


def test_zoho_decides_duplicates():
    """Marketplace batches: a document posted from here and deleted in Zoho since is let go (its posting kept as
    "deleted"); the same number in another upload is held only while Zoho still has it, else it is just a warning."""
    from types import SimpleNamespace as NS

    from app.core.db import session_factory, set_tenant
    from app.models import Client, Org, SalesBatch, SalesInvoice, User, ZohoPost
    from app.sales import eco_service as es
    from app.sales.service import mark_duplicates
    from app.zoho.client import ZohoError

    class Z:
        def get(self, path, **kw):
            if path.endswith("/GONE"):
                raise ZohoError("The invoice does not exist.", 404, 5)
            return {"invoice": {"invoice_id": path.rsplit("/", 1)[-1]}}

    with session_factory()() as db:
        set_tenant(db, None, True)
        o = db.scalar(select(Org).join(Client, Client.id == Org.client_id).where(Client.name == "Eco Test Traders"))
        f, uid = o.firm_id, db.scalars(select(User)).first().id
        b1 = SalesBatch(firm_id=f, client_id=o.client_id, org_id=o.id, name="Oct", status="ready", source="eco", created_by=uid)
        b2 = SalesBatch(firm_id=f, client_id=o.client_id, org_id=o.id, name="Oct again", status="ready", source="eco", created_by=uid)
        db.add_all([b1, b2])
        db.flush()
        mk = lambda b, no, st: SalesInvoice(firm_id=f, client_id=o.client_id, org_id=o.id, batch_id=b.id, source="eco", filename=no,  # noqa: E731
                                           invoice_no=no, doc_type="invoice", status=st, total=Decimal("100"), extracted={}, warnings=[])
        gone, kept, wait = mk(b1, "DZ-1", "posted"), mk(b1, "DZ-2", "posted"), mk(b1, "DZ-3", "approved")
        db.add_all([gone, kept, wait])
        db.flush()
        for inv, zid in ((gone, "GONE"), (kept, "KEPT")):
            db.add(ZohoPost(firm_id=f, client_id=o.client_id, org_id=o.id, entity_type="sales_invoice", entity_id=inv.id, action="invoice",
                            request={}, status="posted", zoho_id=zid, posted_by=uid))
        db.flush()
        assert es.release_deleted(db, Z(), [gone, kept]) == 1
        assert gone.status == "skipped" and gone.extracted["deleted_in_zoho"]["zoho_id"] == "GONE" and kept.status == "posted"
        assert db.scalar(select(ZohoPost).where(ZohoPost.entity_id == gone.id)).status == "deleted"
        again = {no: mk(b2, no, "draft") for no in ("DZ-1", "DZ-2", "DZ-3")}
        db.add_all(again.values())
        db.flush()
        mark_duplicates(db, b2)
        assert again["DZ-1"].duplicate_of is None and again["DZ-2"].duplicate_of == kept.id and again["DZ-3"].duplicate_of is None
        assert any(w.startswith("Also in another upload") for w in again["DZ-3"].warnings)
        db.rollback()


def test_reimbursement_is_not_a_charge():
    """A marketplace reimbursement (lost / damaged stock) is kept out of the charges; the payout still adds up to the bank."""
    from app.sales.eco import Line, _payout

    lines = [Line(ref="T", date=None, order_id="O-1", doc_no=None, value=Decimal("1000"), tcs=Decimal("5"), tds=Decimal("1"),
                  net=Decimal("800")),
             Line(ref="T", date=None, order_id="O-2", doc_no=None, value=Decimal("0"), tcs=Decimal("0"), tds=Decimal("0"),
                  net=Decimal("293.77"), kind="Adjustment", note="FBA Inventory Reimbursement - Customer Return")]
    p = _payout("T", None, lines)
    assert p.bank == Decimal("1093.77") and p.charges == Decimal("194.00")
    (r,) = [x for x in p.others if x.get("reimbursement")]
    assert Decimal(str(r["net"])) == Decimal("293.77") and r["orders"] == ["O-2"]


def test_reimbursement_rules():
    """Stock lost or damaged goes back to an account; a refund of the marketplace's charges is a vendor credit; any other
    reimbursement is asked about."""
    from types import SimpleNamespace as NS

    from app.sales import eco_service as es

    cfg = {"reimbursement_rules": es.REIMBURSEMENT_RULES}
    assert es.reimbursement_kind(cfg, "Reimbursement · FBA Inventory Reimbursement - Customer Return") == "account"
    assert es.reimbursement_kind(cfg, "Reimbursement · SAFE-T Claim ID: 1") == "account"
    assert es.reimbursement_kind(cfg, "Reimbursement · Referral fee reimbursement") == "vendor credit"
    assert es.reimbursement_kind(cfg, "Reimbursement · Something new") is None
    p = NS(others=[{"what": "Reimbursement · Reimbursement issued for lost or damaged package", "net": "670.20", "reimbursement": True},
                   {"what": "Reimbursement · Referral fee reimbursement", "net": "50", "reimbursement": True},
                   {"what": "Reimbursement · Something new", "net": "10", "reimbursement": True}])
    assert (es.reimbursed(p, cfg, "account"), es.reimbursed(p, cfg, "vendor credit"), es.reimbursed(p, cfg, None)) == \
        (Decimal("670.20"), Decimal("50"), Decimal("10"))


def test_fee_refunds_are_vendor_credits():
    from app.sales import eco_service as es
    from app.sales.eco import Line, is_reimbursement

    z = Decimal("0")
    fr = Line(ref="T", date=None, order_id="O", doc_no=None, value=z, tcs=z, tds=z, net=Decimal("66.08"), kind="Fulfilment Fee Refund",
              note="Fulfillment Fee Refund")
    wr = Line(ref="T", date=None, order_id="O", doc_no=None, value=z, tcs=z, tds=z, net=Decimal("64.90"), kind="Shipping Services",
              note="Amazon Easy Ship Weight Handling Fee Reversal")
    fee = Line(ref="T", date=None, order_id="O", doc_no=None, value=z, tcs=z, tds=z, net=Decimal("-64.90"), kind="Shipping Services",
               note="Easy Ship weight handling fees")
    assert is_reimbursement(fr) and is_reimbursement(wr) and not is_reimbursement(fee)
    cfg = {"reimbursement_rules": es.REIMBURSEMENT_RULES}
    assert es.reimbursement_kind(cfg, "Reimbursement · Fulfillment Fee Refund") == "vendor credit"
    assert es.reimbursement_kind(cfg, "Reimbursement · Amazon Easy Ship Weight Handling Fee Reversal") == "vendor credit"


def test_payout_orders_already_paid_in_zoho():
    """An order whose invoice Zoho has as paid is already received: left out of the receipt (no advance), its TDS goes to
    the journal. The same number on another date (last year's numbering) is not that invoice."""
    from app.core.db import session_factory, set_tenant
    from app.models import Client, Customer, DepositAccount, EcoPayout, EcoSettlement, LedgerAccount, Org, SalesBatch, SalesInvoice, User, Vendor
    from app.sales import eco_service as es

    with session_factory()() as db:
        set_tenant(db, None, True)
        o = db.scalar(select(Org).join(Client, Client.id == Org.client_id).where(Client.name == "Eco Test Traders"))
        f = o.firm_id
        bank = DepositAccount(firm_id=f, org_id=o.id, name="Amazon clearing", external_account_id="B1")
        tcs = LedgerAccount(firm_id=f, org_id=o.id, name="TCS receivable", account_type="other current asset", external_account_id="A1")
        tds = LedgerAccount(firm_id=f, org_id=o.id, name="TDS receivable", account_type="other current asset", external_account_id="A2")
        v = Vendor(firm_id=f, org_id=o.id, name="Amazon Seller Services", external_contact_id="V1")
        cu = Customer(firm_id=f, org_id=o.id, name="Online B2C", external_contact_id="C1")
        db.add_all([bank, tcs, tds, v, cu])
        db.flush()
        es.save_settings(db, o, {"customer_mode": "common", "common_name": "Online B2C", "vendors": {"Amazon": v.id},
                                 "tcs_account_id": tcs.id, "tds_account_id": tds.id, "apply_bills": True})
        uid = db.scalar(select(User.id).where(User.email == "admin@sreshta.local"))
        sb = SalesBatch(firm_id=f, client_id=o.client_id, org_id=o.id, name="t", status="ready", source="eco", created_by=uid)
        db.add(sb)
        db.flush()
        for no, oid in (("PD-1", "P1"), ("PD-2", "P2"), ("PD-3", "P3")):
            db.add(SalesInvoice(firm_id=f, client_id=o.client_id, org_id=o.id, batch_id=sb.id, source="eco", filename=no, invoice_no=no,
                                doc_type="invoice", order_id=oid, marketplace="Amazon", status="skipped", invoice_date=date(2026, 4, 10),
                                extracted={"order_ids": [oid], "in_zoho": True}))
        s = EcoSettlement(firm_id=f, client_id=o.client_id, org_id=o.id, marketplace="Amazon", format_key="amazon_transactions",
                          name="t", bank_account_id=bank.id, upload_ids=[], created_by=uid)
        db.add(s)
        db.flush()
        p = EcoPayout(firm_id=f, org_id=o.id, settlement_id=s.id, ref="T-2", date=date(2026, 4, 20), bank=Decimal("1386"),
                      sales=Decimal("1500"), refunds=Decimal("0"), tcs=Decimal("0"), tds=Decimal("4"), charges=Decimal("110"),
                      orders=[{"order_id": "P1", "value": "1000", "tds": "4"}, {"order_id": "P2", "value": "300"},
                              {"order_id": "P3", "value": "200"}],
                      others=[], problems=[], status="approved")
        db.add(p)
        db.flush()
        live = es.Live(invoices={"PD2": {"invoice_id": "I2", "customer_id": "C1", "balance": Decimal("300"), "number": "PD-2"},
                                 "PD3": {"invoice_id": "I3", "customer_id": "C1", "balance": Decimal("200"), "number": "PD-3"}},
                       credits={}, bills=[{"bill_id": "BL1", "number": "F-1", "date": "2026-04-01", "balance": Decimal("500")}],
                       paid={("PD1", "2026-04-10"), ("PD3", "2025-04-10")})
        items = es.payout_plan(db, s, [p], live)
        got = {i.action.split(":")[0]: i for i in items}
        assert got["received"].done and got["received"].amount == Decimal("1000")
        pay = got["payment"]
        assert pay.body["amount"] == 500.0 and pay.extra["advance"] == "0"  # P1 not in it, nothing left over as advance
        assert {x["invoice_id"] for x in pay.body["invoices"]} == {"I2", "I3"}  # PD-3 of last year is not this PD-3
        assert "journal" not in got  # its TDS is the firm's to book
        assert "transfer" not in got
        db.rollback()


def test_every_file_of_a_part_is_read(tmp_path):
    """Two files of one part in one upload (two months' reports, a settlement's electronic and COD files): both are read."""
    from app.sales.eco_read import read_format

    head = "Inv No,Amount\n"
    a, b = tmp_path / "apr.csv", tmp_path / "may.csv"
    a.write_text(head + "IN-1,100\n")
    b.write_text(head + "IN-2,200\nIN-3,300\n")
    fmt = {"parts": [{"label": "Invoices", "fields": {"doc_no": "Inv No", "value": "Amount"}}]}
    rows, _ = read_format([a, b], fmt)
    assert len(rows) == 3


def test_fix_keys():
    from app.api.eco import _fix_key

    assert _fix_key('Amazon reimbursed 9.00 ... pick an account in "Reimbursements credited back to", then Save')[0] == "reimburse_account_id"
    assert _fix_key('Flipkart gave back 14.52 ... pick an account in "Charges account for vendor credits", then Save')[0] == "fee_refund_account_id"
    assert _fix_key("Something else 12.50")[1] == "none"


def test_open_invoice_of_another_year_is_not_this_one():
    from types import SimpleNamespace as NS

    from app.sales import eco_service as es

    inv = NS(invoice_date=date(2026, 4, 17))
    assert es.same_day({"date": "2026-04-17"}, inv)
    assert not es.same_day({"date": "2024-04-18"}, inv)
    assert es.same_day({}, inv)


def test_payout_order_matched_by_the_reports_invoice_number():
    """No sales report in the app, but the settlement names the invoice: the receipt goes to that Zoho invoice of the
    marketplace customer; one Zoho has as paid is left out."""
    from app.core.db import session_factory, set_tenant
    from app.models import Client, Customer, DepositAccount, EcoPayout, EcoSettlement, Org, User
    from app.sales import eco_service as es

    with session_factory()() as db:
        set_tenant(db, None, True)
        o = db.scalar(select(Org).join(Client, Client.id == Org.client_id).where(Client.name == "Eco Test Traders"))
        f = o.firm_id
        bank = DepositAccount(firm_id=f, org_id=o.id, name="Flipkart clearing", external_account_id="B9")
        cu = Customer(firm_id=f, org_id=o.id, name="Flipkart B2C", external_contact_id="CF")
        db.add_all([bank, cu])
        db.flush()
        es.save_settings(db, o, {"customer_mode": "marketplace", "names": {"Flipkart": "Flipkart B2C"}})
        uid = db.scalar(select(User.id).where(User.email == "admin@sreshta.local"))
        s = EcoSettlement(firm_id=f, client_id=o.client_id, org_id=o.id, marketplace="Flipkart", format_key="flipkart_settlement",
                          name="t", bank_account_id=bank.id, upload_ids=[], created_by=uid)
        db.add(s)
        db.flush()
        p = EcoPayout(firm_id=f, org_id=o.id, settlement_id=s.id, ref="F-1", date=date(2026, 9, 20), bank=Decimal("900"),
                      sales=Decimal("1000"), refunds=Decimal("0"), tcs=Decimal("0"), tds=Decimal("0"), charges=Decimal("100"),
                      orders=[{"order_id": "OD1", "doc_no": "FK-1", "value": "600"}, {"order_id": "OD2", "doc_no": "FK-2", "value": "400"}],
                      others=[], problems=[], status="approved")
        db.add(p)
        db.flush()
        live = es.Live(invoices={"FK1": {"invoice_id": "Z1", "customer_id": "CF", "balance": Decimal("620"), "number": "FK-1", "date": "2026-09-13"}},
                       credits={}, bills=[], paid={("FK2", "2026-09-14")})
        items = es.payout_plan(db, s, [p], live)
        got = {i.action.split(":")[0]: i for i in items}
        assert got["received"].amount == Decimal("400")
        # the order is paid, so its invoice is knocked off in full (620), though the report shows 600
        assert got["payment"].body["invoices"] == [{"invoice_id": "Z1", "amount_applied": 620.0}] and got["payment"].body["customer_id"] == "CF"
        assert got["payment"].body["amount"] == 620.0
        assert got["payment"].extra["advance"] == "0"
        db.rollback()


def test_shifted_row_is_realigned(tmp_path):
    """A row with an unheaded extra cell (Myntra's Seller ID) is read in the right columns, and one repeating a line
    already there is not read twice."""
    from app.sales.eco_read import read_format

    f = tmp_path / "nod.csv"
    f.write_text("Seller,Amount,Type,UTR,Ref\n"
                 "ONE81,-75.52,debit,U1,R1\n"
                 "ONE81,71283,-75.52,debit,U1,R1\n"
                 "ONE81,71283,-42.48,debit,U2,R2\n")
    fmt = {"parts": [{"label": "NOD", "fields": {"value": "Amount", "payout_ref": "UTR", "note": "Ref"}}]}
    rows, _ = read_format([f], fmt)
    assert [(str(r.values["value"]), r.values["payout_ref"]) for r in rows] == [("-75.52", "U1"), ("-42.48", "U2")]


def test_second_part_of_an_order_is_received():
    """Myntra pays an order in two parts: the first knocks its invoice off in full, the second is not an advance."""
    from app.core.db import session_factory, set_tenant
    from app.models import Client, Customer, DepositAccount, EcoPayout, EcoSettlement, Org, User
    from app.sales import eco_service as es

    with session_factory()() as db:
        set_tenant(db, None, True)
        o = db.scalar(select(Org).join(Client, Client.id == Org.client_id).where(Client.name == "Eco Test Traders"))
        f = o.firm_id
        bank = DepositAccount(firm_id=f, org_id=o.id, name="Myntra clearing", external_account_id="B7")
        cu = Customer(firm_id=f, org_id=o.id, name="Myntra B2C", external_contact_id="CM")
        db.add_all([bank, cu])
        db.flush()
        es.save_settings(db, o, {"customer_mode": "marketplace", "names": {"Myntra": "Myntra B2C"}})
        uid = db.scalar(select(User.id).where(User.email == "admin@sreshta.local"))
        s = EcoSettlement(firm_id=f, client_id=o.client_id, org_id=o.id, marketplace="Myntra", format_key="myntra_settlement",
                          name="t", bank_account_id=bank.id, upload_ids=[], created_by=uid)
        db.add(s)
        db.flush()
        ps = [EcoPayout(firm_id=f, org_id=o.id, settlement_id=s.id, ref=f"M-{i}", date=date(2026, 9, 10 + i), bank=Decimal(v),
                        sales=Decimal(v), refunds=Decimal("0"), tcs=Decimal("0"), tds=Decimal("0"), charges=Decimal("0"),
                        orders=[{"order_id": "X1", "doc_no": "MY-1", "value": v}], others=[], problems=[], status="approved")
              for i, v in ((1, "120"), (2, "377"))]
        db.add_all(ps)
        db.flush()
        live = es.Live(invoices={"MY1": {"invoice_id": "Z1", "customer_id": "CM", "balance": Decimal("497"), "number": "MY-1", "date": "2026-09-05"}},
                       credits={}, bills=[])
        items = es.payout_plan(db, s, ps, live)
        pays = [i for i in items if i.action.startswith("payment")]
        assert len(pays) == 1 and pays[0].body["amount"] == 497.0
        assert any(i.action == "received" and i.entity_id == ps[1].id for i in items)
        db.rollback()


def test_fifo_applies_unmatched_money_oldest_first():
    from app.sales.eco_service import fifo_apply

    q = [("A", {"invoice_id": "A", "date": "2026-09-01", "number": "A"}), ("B", {"invoice_id": "B", "date": "2026-09-03", "number": "B"}),
         ("C", {"invoice_id": "C", "date": "2026-09-20", "number": "C"})]
    bal = {"A": Decimal("100"), "B": Decimal("300"), "C": Decimal("50")}
    alloc = [{"invoice_id": "B", "amount_applied": 10.0}]
    left = fifo_apply(alloc, Decimal("250"), q, bal, "2026-09-10")
    assert left == 0 and alloc == [{"invoice_id": "B", "amount_applied": 160.0}, {"invoice_id": "A", "amount_applied": 100.0}]
    assert bal == {"A": 0, "B": Decimal("150"), "C": Decimal("50")}
    left = fifo_apply([], Decimal("500"), q, bal, "2026-09-10")  # C is after the payment: not touched
    assert left == Decimal("350") and bal["C"] == Decimal("50")


def test_invoice_wise_report():
    from app.sales import eco_report

    payouts = [{"id": 1, "ref": "UTR1", "date": "2026-09-10", "orders": [{"order_id": "O1", "doc_no": "INV-1"}, {"order_id": "O9", "doc_no": "X-9"}]}]
    invoices = [{"invoice_id": "I1", "invoice_number": "INV-1", "date": "2026-09-01", "total": 500, "balance": 0},
                {"invoice_id": "I2", "invoice_number": "60123", "date": "2026-09-02", "total": 300, "balance": 100,
                 "notes": "Source: x; Myntra order ID: 60123; Order status: C"}]
    payments = [{"payment_id": "P1", "payment_number": "R-1", "reference_number": "UTR1", "date": "2026-09-10", "amount": 1000, "unused_amount": 300}]
    posts = [{"entity_id": 1, "action": "payment:x", "path": "/customerpayments",
              "body": {"reference_number": "UTR1", "date": "2026-09-10", "amount": 1000, "invoices": [{"invoice_id": "I1", "amount_applied": 500}]}},
             {"entity_id": 1, "action": "fifo:P1:I2", "path": "/invoices/I2/credits", "body": {"invoice_payments": [{"payment_id": "P1", "amount_applied": 200}]}}]
    rep = eco_report.build(payouts, posts, invoices, payments, {})
    r = {x["Invoice no"]: x for x in rep["invoices"]}
    assert r["INV-1"]["Order id"] == "O1" and r["INV-1"]["How matched"] == "Invoice number in the settlement" and r["INV-1"]["Status"] == "Cleared"
    assert r["60123"]["Order id"] == "60123" and r["60123"]["Zoho receipt"] == "R-1" and r["60123"]["Status"] == "Part paid"
    assert r["60123"]["Amount matched"] == Decimal("200")
    assert rep["not_matched"][0]["Left as advance"] == Decimal("300") and "O9" in rep["not_matched"][0]["Orders with no Zoho invoice"]
    sm = dict(rep["summary"])
    assert sm["Receipt amount"] == Decimal("1000") and sm["Left as advance"] == Decimal("300") and sm["Matched to invoices in all"] == Decimal("700")
    assert eco_report.workbook(rep, "t")[:2] == b"PK"


def test_web_store_payment_split(tmp_path):
    """Shopify transactions: each order's money split by how it was paid. Razorpay into its own account, store credit as a
    Sales Discount credit note (no GST) applied to the invoice, COD into the COD account, a refund out of the same account
    against the refund's credit note, and never an advance. With no payments file the order is listed as needing a split."""
    import csv as _csv

    from app.core.db import session_factory, set_tenant
    from app.models import Client, Customer, DepositAccount, EcoPayout, EcoSettlement, LedgerAccount, Org, SalesBatch, SalesInvoice, User, ZohoPost
    from app.sales import eco_service as es
    from app.sales import web_payments as wp
    from app.sales.eco_formats import SETTLEMENT_FORMATS

    head = ["Order", "Name", "Kind", "Gateway", "Created At", "Status", "Amount", "Currency"]
    lines = [["9001", "#W1", "sale", "Razorpay", "2026-04-26 10:00:00 +0530", "success", "800.00", "INR"],
             ["9001", "#W1", "sale", "shopify_store_credit", "2026-04-26 10:00:00 +0530", "success", "200.00", "INR"],
             ["9002", "#W2", "sale", "Cash on Delivery (COD)", "2026-04-26 12:00:00 +0530", "success", "590.00", "INR"],
             ["9003", "#W3", "authorization", "Razorpay", "2026-04-26 13:00:00 +0530", "success", "300.00", "INR"],
             ["9003", "#W3", "sale", "Razorpay", "2026-04-26 13:00:00 +0530", "failure", "300.00", "INR"],
             ["9004", "#W4", "refund", "Razorpay", "2026-04-28 09:00:00 +0530", "success", "250.00", "INR"],
             ["9005", "#W5", "sale", "Razorpay", "2026-04-26 14:00:00 +0530", "success", "400.00", "INR"]]
    f = tmp_path / "transactions_export.csv"
    with f.open("w", newline="") as fh:
        w = _csv.writer(fh)
        w.writerow(head)
        w.writerows(lines)
    assert eco.detect([f], SETTLEMENT_FORMATS) == "shopify_transactions"
    payouts, _ = eco.read_settlement([f], preset("settlement", "shopify_transactions"))
    by = {p.ref: p for p in payouts}
    assert set(by) == {"2026-04-26 · Razorpay", "2026-04-26 · store_credit", "2026-04-26 · cod", "2026-04-28 · Razorpay"}
    assert [o["doc_no"] for o in by["2026-04-26 · Razorpay"].orders] == ["#W1", "#W5"]  # authorisation and failure left out
    assert by["2026-04-28 · Razorpay"].orders[0]["value"] in ("-250.00", "-250", Decimal("-250"))

    with session_factory()() as db:
        set_tenant(db, None, True)
        o = db.scalar(select(Org).join(Client, Client.id == Org.client_id).where(Client.name == "Eco Test Traders"))
        fid = o.firm_id
        rzp = DepositAccount(firm_id=fid, org_id=o.id, name="Razorpay clearing", external_account_id="R1")
        cod = DepositAccount(firm_id=fid, org_id=o.id, name="COD clearing", external_account_id="D1")
        disc = LedgerAccount(firm_id=fid, org_id=o.id, name="Sales Discount", account_type="income", external_account_id="SD")
        cu = Customer(firm_id=fid, org_id=o.id, name="Shopify B2C", external_contact_id="CS")
        db.add_all([rzp, cod, disc, cu])
        db.flush()
        es.save_settings(db, o, {"discount_account_id": disc.id, "store_credit": {"mode": "credit_note"},
                                 "channels": {"Shopify": {"cod_account_id": cod.id, "accounts": {"Razorpay": rzp.id}}}})
        uid = db.scalar(select(User.id).where(User.email == "admin@sreshta.local"))
        sb = SalesBatch(firm_id=fid, client_id=o.client_id, org_id=o.id, name="w", status="ready", source="eco", created_by=uid)
        db.add(sb)
        db.flush()
        docs = {}
        for no, typ, orig, total in (("#W1", "invoice", None, "1000"), ("#W2", "invoice", None, "590"), ("#W4", "invoice", None, "500"),
                                     ("#W4-R", "credit_note", "#W4", "250"), ("#W5", "invoice", None, "400")):
            d = SalesInvoice(firm_id=fid, client_id=o.client_id, org_id=o.id, batch_id=sb.id, source="eco", filename=no, invoice_no=no,
                             doc_type=typ, ref_invoice_no=orig, invoice_date=date(2026, 4, 26), order_id="9" + no, marketplace="Shopify",
                             status="posted", place_of_supply="29", total=Decimal(total), extracted={"order_ids": ["9" + no]})
            db.add(d)
            docs[no] = d
        db.flush()
        db.add(ZohoPost(firm_id=fid, client_id=o.client_id, org_id=o.id, entity_type="sales_invoice", entity_id=docs["#W4-R"].id, action="creditnote", posted_by=uid,
                        status="posted", zoho_id="CN44"))
        s = EcoSettlement(firm_id=fid, client_id=o.client_id, org_id=o.id, marketplace="Shopify", format_key="shopify_transactions",
                          name="w", bank_account_id=rzp.id, upload_ids=[], created_by=uid)
        db.add(s)
        db.flush()
        rows = []
        for p in payouts:
            ep = EcoPayout(firm_id=fid, org_id=o.id, settlement_id=s.id, ref=p.ref, date=p.date, bank=p.bank, sales=p.sales,
                           refunds=p.refunds, tcs=p.tcs, tds=p.tds, charges=p.charges,
                           orders=[{k: str(v) if isinstance(v, Decimal) else v for k, v in x.items()} for x in p.orders],
                           others=[], problems=[], status="approved")
            db.add(ep)
            rows.append(ep)
        db.flush()
        live = es.Live(invoices={"W1": {"invoice_id": "I1", "customer_id": "CS", "balance": Decimal("1000"), "number": "#W1", "date": None},
                                 "W2": {"invoice_id": "I2", "customer_id": "CS", "balance": Decimal("590"), "number": "#W2", "date": None}},
                       credits={}, bills=[])
        items = wp.web_payment_plan(db, s, rows, live)
        got = {(i.extra["payout"], i.action): i for i in items}
        # Razorpay: only #W1 has an open invoice; #W5 isn't in Zoho, so it is listed, not taken as an advance
        r = got[("2026-04-26 · Razorpay", "payment")]
        assert not r.problem and r.body["account_id"] == "R1" and r.body["amount"] == 800.0
        assert r.body["invoices"] == [{"invoice_id": "I1", "amount_applied": 800.0}] and r.extra["not_applied"] == ["#W5"]
        # store credit: a credit note to Sales Discount, no tax, applied to #W1's invoice
        sc = got[("2026-04-26 · store_credit", "storecredit:#W1")]
        assert not sc.problem and sc.path == "/creditnotes" and sc.params == {"invoice_id": "I1"}
        assert sc.body["line_items"][0]["account_id"] == "SD" and "tax_id" not in sc.body["line_items"][0]
        assert sc.body["line_items"][0]["rate"] == 200.0
        # COD into the COD account
        c = got[("2026-04-26 · cod", "payment")]
        assert c.body["account_id"] == "D1" and c.body["payment_mode"] == "Cash" and c.body["amount"] == 590.0
        # the refund out of Razorpay against the refund's credit note
        rf = got[("2026-04-28 · Razorpay", "refund:#W4")]
        assert not rf.problem and rf.path == "/creditnotes/CN44/refunds" and rf.body["from_account_id"] == "R1"
        assert rf.body["amount"] == 250.0
        # store credit as a liability instead: a receipt from that account
        es.save_settings(db, o, {"discount_account_id": disc.id, "store_credit": {"mode": "liability", "account_id": rzp.id},
                                 "channels": {"Shopify": {"cod_account_id": cod.id, "accounts": {"Razorpay": rzp.id}}}})
        items = wp.web_payment_plan(db, s, rows, live)
        assert any(i.action == "payment" and i.extra["payout"] == "2026-04-26 · store_credit" for i in items)
        # an order paid partly with store credit that no payments file splits
        assert wp.needs_split(db, o.id, "Shopify", ["#W1", "#W9"]) == ["#W9"]
        db.rollback()


def test_receipts_by_day_and_source_rows(tmp_path):
    """Setting "receipts by day": a payout's receipt is split into one receipt per invoice date. Every document keeps the
    file and rows it was read from, for the Zoho log."""
    from app.core.db import session_factory, set_tenant
    from app.models import Client, Customer, DepositAccount, EcoPayout, EcoSettlement, Org, SalesBatch, SalesInvoice, User
    from app.sales import eco_service as es

    f = tmp_path / "mtr.csv"
    f.write_bytes(mtr_csv())
    docs, _ = eco.read_sales([f], preset("sales", "amazon_mtr"))
    d = next(x for x in docs if x.no == "IN-101")
    assert d.source == [("mtr.csv", d.source[0][1], 2)]
    assert es.source_text(d.source, {"mtr.csv": "Amazon April.csv"}).startswith("Amazon April.csv")
    assert es.source_text(d.source).endswith("row 2")

    with session_factory()() as db:
        set_tenant(db, None, True)
        o = db.scalar(select(Org).join(Client, Client.id == Org.client_id).where(Client.name == "Eco Test Traders"))
        fid = o.firm_id
        clearing = DepositAccount(firm_id=fid, org_id=o.id, name="Myntra clearing", external_account_id="MS")
        cu = Customer(firm_id=fid, org_id=o.id, name="Myntra B2C", external_contact_id="CM")
        db.add_all([clearing, cu])
        db.flush()
        es.save_settings(db, o, {"channels": {"Myntra": {"receipts": "day"}}})
        uid = db.scalar(select(User.id).where(User.email == "admin@sreshta.local"))
        sb = SalesBatch(firm_id=fid, client_id=o.client_id, org_id=o.id, name="m", status="ready", source="eco", created_by=uid)
        db.add(sb)
        db.flush()
        for no, d_ in (("MY-1", date(2026, 5, 3)), ("MY-2", date(2026, 5, 3)), ("MY-3", date(2026, 5, 9))):
            db.add(SalesInvoice(firm_id=fid, client_id=o.client_id, org_id=o.id, batch_id=sb.id, source="eco", filename=no, invoice_no=no,
                                doc_type="invoice", invoice_date=d_, order_id="O" + no, marketplace="Myntra", status="posted",
                                extracted={"order_ids": ["O" + no]}))
        s = EcoSettlement(firm_id=fid, client_id=o.client_id, org_id=o.id, marketplace="Myntra", format_key="myntra_settlement",
                          name="May payouts", bank_account_id=clearing.id, upload_ids=[], created_by=uid)
        db.add(s)
        db.flush()
        p = EcoPayout(firm_id=fid, org_id=o.id, settlement_id=s.id, ref="UTR-5", date=date(2026, 5, 20), bank=Decimal("600"),
                      sales=Decimal("600"), refunds=Decimal("0"), tcs=Decimal("0"), tds=Decimal("0"), charges=Decimal("0"),
                      orders=[{"order_id": "OMY-" + str(i), "value": "200"} for i in (1, 2, 3)], others=[], problems=[], status="approved")
        db.add(p)
        db.flush()
        live = es.Live(invoices={f"MY{i}": {"invoice_id": f"I{i}", "customer_id": "CM", "balance": Decimal("200"), "number": f"MY-{i}",
                                            "date": None} for i in (1, 2, 3)}, credits={}, bills=[])
        items = [i for i in es.payout_plan(db, s, [p], live) if i.action.startswith("payment")]
        assert sorted((i.body["date"], i.body["amount"], len(i.body["invoices"])) for i in items) == [("2026-05-03", 400.0, 2),
                                                                                                         ("2026-05-09", 200.0, 1)]
        assert len({i.action for i in items}) == 2 and all(i.body["reference_number"] == "UTR-5" for i in items)
        assert all(i.extra["source"] == "May payouts · payout UTR-5" for i in items)
        # per payout (the default): one receipt
        es.save_settings(db, o, {"channels": {}})
        items = [i for i in es.payout_plan(db, s, [p], live) if i.action.startswith("payment")]
        assert len(items) == 1 and items[0].body["amount"] == 600.0 and items[0].body["date"] == "2026-05-20"
        db.rollback()


def test_two_company_profiles_read_the_same_file_their_own_way():
    """Nothing is fixed to one company: the same upload read under two companies' settings gives each its own numbering,
    state spellings, books lock, TDS / TCS rates and place of supply, and neither company's settings touch the other."""
    c = TestClient(app)
    h = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": "admin@sreshta.local", "password": PW}).json()["token"]}
    x = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    inv = [{"Invoice Number": "P-1", "Invoice Date": "01-04-2026", "Ship-to State": "Karnataka", "Taxable Value": 1000, "GST Rate %": 18,
            "CGST": 90, "SGST": 90, "Invoice Value": 1180},
           {"Invoice Number": "P-2", "Invoice Date": "02-04-2026", "Ship-to State": "Keralam", "Taxable Value": 500, "GST Rate %": 18,
            "IGST": 90, "Invoice Value": 590}]
    data = template_xlsx(inv)
    out = {}
    for name, gstin, cfg in (
            ("Profile A Traders", "29AAKFA1234L1ZI", {"numbering": {"Direct": {"prefix": "A/", "when": "always"}}, "lock_date": "2026-04-01",
                                                     "rates": {"Direct": {"tcs": 1, "tds": 0.5}}}),
            ("Profile B Retail", "27AAKFB1234L1ZE", {"numbering": {"Direct": {"suffix": "-B", "when": "clash"}}, "states": {"Keralam": "KL"}})):
        cid = c.post("/api/admin/clients", headers=h, json={"name": name, "gstin": gstin}).json()["id"]
        oid = c.post(f"/api/admin/clients/{cid}/orgs", headers=h, json={"name": f"{name} (Zoho Books)"}).json()["id"]
        r = c.put(f"/api/orgs/{oid}/eco-settings", headers=h, json=cfg)
        assert r.status_code == 200, r.text
        ins = c.post(f"/api/clients/{cid}/eco/inspect", headers=h, data={"org_id": str(oid), "kind": "sales"},
                     files=[("files", ("same.xlsx", data, x))]).json()
        b = _wait(c, h, c.post(f"/api/clients/{cid}/eco/sales-batches", headers=h,
                               json={"org_id": oid, "upload_ids": ins["upload_ids"], "format_key": "template_sales"}).json()["id"])
        assert b["status"] == "ready", b
        rv = {i["invoice_no"]: i for i in c.get(f"/api/sales-batches/{b['id']}/review", headers=h).json()["invoices"]}
        dr = c.get(f"/api/sales-batches/{b['id']}/dry-run", headers=h).json()
        out[name] = (rv, dr)
    rv, dr = out["Profile A Traders"]
    # A: its own prefix on every invoice, the locked day held, an unknown spelling of Kerala stops the run
    assert set(rv) == {"A/P-1", "A/P-2"}, set(rv)
    assert any("locked" in p for p in rv["A/P-1"]["problems"]), rv["A/P-1"]
    assert dr["stopped"] and any("Keralam" in s for s in dr["stopped"]), dr["stopped"]
    assert dr["rates"] == {"tcs": 1.0, "tds": 0.5}
    rv, dr = out["Profile B Retail"]
    # B: numbers as in the file, Keralam known, sold from Maharashtra so both invoices are inter-state
    assert set(rv) == {"P-1", "P-2"}, set(rv)
    assert rv["P-2"]["place_of_supply"] == "32" and rv["P-2"]["inter_state"] is True and rv["P-1"]["inter_state"] is True
    assert not dr["stopped"] and not any("locked" in p for i in rv.values() for p in i["problems"])
    assert dr["rates"] == {"tcs": 0.5, "tds": 0.1}


def test_file_check_comes_before_the_zoho_comparison(monkeypatch):
    """Step 1 reads the file alone: per month x GSTIN, invoices and credit notes with taxable value, CGST / SGST / IGST,
    value and TCS / TDS, the report's figures beside them, by rate / HSN / state, and every line. Nothing is approved or
    posted until step 2, the comparison with Zoho, has run."""
    c = TestClient(app)
    h = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": "admin@sreshta.local", "password": PW}).json()["token"]}
    cid = c.post("/api/admin/clients", headers=h, json={"name": "File Check Traders", "gstin": "29AAKFC4321L1ZI"}).json()["id"]
    oid = c.post(f"/api/admin/clients/{cid}/orgs", headers=h, json={"name": "File Check (Zoho Books)"}).json()["id"]
    x = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    inv = [{"Invoice Number": "F-1", "Invoice Date": "03-04-2026", "Ship-to State": "Karnataka", "HSN": "33051090", "Quantity": 2,
            "Taxable Value": 1000, "GST Rate %": 18, "CGST": 90, "SGST": 90, "Invoice Value": 1180, "TCS": 5, "TDS": 1},
           {"Invoice Number": "F-2", "Invoice Date": "04-04-2026", "Ship-to State": "Kerala", "HSN": "33051090", "Quantity": 1,
            "Taxable Value": 500, "GST Rate %": 5, "IGST": 25, "Invoice Value": 525, "TCS": 2.5, "TDS": 0.5}]
    cns = [{"Credit Note Number": "FC-1", "Credit Note Date": "20-04-2026", "Original Invoice Number": "F-2", "Ship-to State": "Kerala",
            "HSN": "33051090", "Quantity": 1, "Taxable Value": 100, "GST Rate %": 5, "IGST": 5, "Invoice Value": 105}]
    ins = c.post(f"/api/clients/{cid}/eco/inspect", headers=h, data={"org_id": str(oid), "kind": "sales"},
                 files=[("files", ("april.xlsx", template_xlsx(inv, cns), x))]).json()
    b = _wait(c, h, c.post(f"/api/clients/{cid}/eco/sales-batches", headers=h,
                           json={"org_id": oid, "upload_ids": ins["upload_ids"], "format_key": "template_sales"}).json()["id"])
    assert b["status"] == "ready", b
    fc = c.get(f"/api/sales-batches/{b['id']}/file-check", headers=h, params={"lines": True}).json()
    assert fc["compared"] is False and not fc["stopped"]
    rows = {r["doc_type"]: r for r in fc["rows"]}
    i, cn = rows["invoice"], rows["credit_note"]
    assert (i["n"], i["taxable"], i["cgst"], i["sgst"], i["igst"], i["value"]) == (2, "1500.00", "90.00", "90.00", "25.00", "1705.00")
    assert (i["tcs"], i["tds"], i["r_taxable"], i["diff_taxable"], i["diff_tax"], i["diff_value"]) == ("7.50", "1.50", "1500.00", "0.00", "0.00", "0.00")
    assert (cn["n"], cn["taxable"], cn["igst"], cn["value"]) == (1, "100.00", "5.00", "105.00")
    (net,) = fc["net"]
    assert (net["taxable"], net["igst"], net["value"], net["tcs_rate"], net["tds_rate"]) == ("1400.00", "20.00", "1600.00", "7.00", "1.40")
    assert {(r["rate"], r["doc_type"]): r["taxable"] for r in fc["by_rate"]} == {("5", "invoice"): "500.00", ("18", "invoice"): "1000.00",
                                                                                  ("5", "credit_note"): "100.00"}
    assert {(r["hsn"], r["rate"]): (r["qty"], r["taxable"]) for r in fc["by_hsn"]} == {("33051090", "18"): ("2.00", "1000.00"),
                                                                                       ("33051090", "5"): ("0.00", "400.00")}
    assert {r["state"]: r["taxable"] for r in fc["by_state"]} == {"29": "1000.00", "32": "400.00"}
    assert len(fc["lines"]) == 3 and fc["lines"][0]["source"].startswith("april.xlsx")
    # step 2 not done: nothing can be approved
    rv = {r["invoice_no"]: r for r in c.get(f"/api/sales-batches/{b['id']}/review", headers=h).json()["invoices"]}
    assert any("Compare with Zoho first" in p for p in rv["F-1"]["problems"])
    # the comparison with Zoho lifts the hold (Zoho itself stood in for: the recheck with no Zoho changes)
    import app.sales.eco_service as es
    from app.core.db import session_factory, set_tenant
    from app.models import SalesBatch

    with session_factory()() as db:
        set_tenant(db, None, True)
        sb = db.get(SalesBatch, b["id"])
        monkeypatch.setattr(es, "zoho_check", lambda *a, **k: None)
        monkeypatch.setattr(es, "release_deleted", lambda *a, **k: 0)
        monkeypatch.setattr("app.zoho.connection.client_for", lambda *a, **k: None)
        es.recheck(db, sb)
        db.commit()
    rv = {r["invoice_no"]: r for r in c.get(f"/api/sales-batches/{b['id']}/review", headers=h).json()["invoices"]}
    assert not any("Compare with Zoho first" in p for p in rv["F-1"]["problems"])
    assert c.get(f"/api/sales-batches/{b['id']}/file-check", headers=h).json()["compared"] is True
    assert c.get(f"/api/sales-batches/{b['id']}/excel", headers=h).status_code == 200
