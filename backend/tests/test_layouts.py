"""Upload templates (filled in and uploaded back with no setup) and a client's own file layout mapped once."""

import io
from datetime import date
from decimal import Decimal

import openpyxl

from tests.test_api import admin, c, deposit_accounts, horizon, ids, wait_ready  # noqa: F401 (fixtures)


def _upload(c, admin, client_id, name, data: bytes, ctype="text/csv"):
    r = c.post(f"/api/clients/{client_id}/uploads", headers=admin, files=[("files", (name, data, ctype))])
    assert r.status_code == 200, r.text
    return r.json()[0]["id"]


def _filled(c, admin, kind, rows):
    r = c.get(f"/api/reco-templates/{kind}", headers=admin)
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.openxml")
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames[1] == "Instructions"
    ws = wb.worksheets[0]
    header = [x.value for x in ws[1]]
    for i, row in enumerate(rows, start=2):
        for k, v in row.items():
            ws.cell(row=i, column=header.index(k) + 1, value=v)
    buf = io.BytesIO()
    wb.save(buf)
    return header, buf.getvalue()


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def test_filled_templates_upload_with_no_setup(c, admin, horizon):
    cid = horizon["id"]
    header, billing = _filled(c, admin, "billing", [
        {"Date": date(2026, 11, 1), "Invoice No": "T-1", "Customer Name": "A", "Invoice Amount": 1000, "UPI": 600, "Cash": 400},
        {"Date": date(2026, 11, 1), "Invoice No": "T-2", "Invoice Amount": 500, "Card": 500},
    ])
    assert header[:4] == ["Date", "Invoice No", "Customer Name", "Invoice Amount"]
    _, stmt = _filled(c, admin, "statement", [
        {"Transaction Date": date(2026, 11, 2), "Amount Received": 600, "Transaction ID": "UTR600", "Payer Name": "A"},
    ])
    b = c.post(f"/api/clients/{cid}/uploads/{_upload(c, admin, cid, 'billing.xlsx', billing, XLSX)}/detect", headers=admin).json()
    s = c.post(f"/api/clients/{cid}/uploads/{_upload(c, admin, cid, 'upi.xlsx', stmt, XLSX)}/detect", headers=admin).json()
    assert b["role"] == "billing" and b["fits"][0]["rows"] == 3 and Decimal(b["fits"][0]["total"]) == 1500  # the Instructions sheet is not read
    assert s["role"] == "statement" and s["fits"][0]["rows"] == 1


ODD_BILLING = """Sales Register
Bill Dt,Bill #,Party,Net Amt,GPay,Swipe,Cash Recd,Status
01/11/2026,S-101,Ravi,1180,1180,,,OK
01/11/2026,S-102,Asha,2000,,1500,500,OK
02/11/2026,S-103,Cancelled,900,900,,,CANCELLED
"""
ODD_UPI = """Txn Dt,Credit Amt,UTR No,From
02/11/2026,1180,UTR1,ravi@ok
"""


def test_map_a_clients_own_layout_once_and_reuse_it(c, admin, horizon):
    cid = horizon["id"]
    up = _upload(c, admin, cid, "register.csv", ODD_BILLING.encode())
    d = c.post(f"/api/clients/{cid}/uploads/{up}/detect", headers=admin).json()
    assert d["role"] is None and not d["fits"]  # no layout reads it yet
    cols = c.get(f"/api/uploads/{up}/columns", headers=admin).json()
    assert cols["columns"][:3] == ["Bill Dt", "Bill #", "Party"]

    fields = c.get("/api/layout-fields", headers=admin).json()
    assert "UPI" in fields["modes"] and [f["field"] for f in fields["kinds"]["billing"] if f["required"]] == ["date", "reference"]

    body = {"upload_id": up, "kind": "billing",
            "columns": {"date": "Bill Dt", "reference": "Bill #", "counterparty": "Party", "invoice_total": "Net Amt"},
            "mode_columns": {"GPay": "UPI", "Swipe": "Card", "Cash Recd": "Cash"},
            "skip": {"column": "Status", "contains": "cancel"}}
    # mistakes are explained, not saved
    assert "Date" in c.post(f"/api/clients/{cid}/layouts/preview", headers=admin, json={**body, "columns": {"reference": "Bill #"}}).json()["detail"]
    assert "once" in c.post(f"/api/clients/{cid}/layouts/preview", headers=admin,
                            json={**body, "mode_columns": {"GPay": "UPI", "Net Amt": "Card"}}).json()["detail"]
    assert "payment mode" in c.post(f"/api/clients/{cid}/layouts/preview", headers=admin, json={**body, "mode_columns": {}}).json()["detail"]

    p = c.post(f"/api/clients/{cid}/layouts/preview", headers=admin, json=body).json()
    assert p["count"] == 3 and p["invoices"] == 2 and {k: Decimal(v) for k, v in p["by_mode"].items()} == {"UPI": 1180, "Card": 1500, "Cash": 500}
    assert p["sample"][0]["date"] == "2026-11-01" and Decimal(p["sample"][0]["invoice_total"]) == 1180

    r = c.post(f"/api/clients/{cid}/layouts", headers=admin, json={**body, "name": "Sales register (GPay, Swipe)"})
    assert r.status_code == 200, r.text
    billing_pid = r.json()["id"]
    prof = next(x for x in c.get("/api/profiles", headers=admin, params={"client_id": cid}).json() if x["id"] == billing_pid)
    assert prof["kind"] == "ledger" and prof["client_id"] == cid and prof["config"]["mapping"]["mode_columns"]["GPay"] == "UPI"
    # only this client sees it
    assert billing_pid not in {x["id"] for x in c.get("/api/profiles", headers=admin).json()}

    # next month's file of the same layout is recognised with no mapping
    up2 = _upload(c, admin, cid, "register dec.csv", ODD_BILLING.encode())
    d = c.post(f"/api/clients/{cid}/uploads/{up2}/detect", headers=admin).json()
    assert d["role"] == "billing" and d["fits"][0]["profile_id"] == billing_pid

    st = _upload(c, admin, cid, "gpay.csv", ODD_UPI.encode())
    r = c.post(f"/api/clients/{cid}/layouts", headers=admin, json={
        "upload_id": st, "kind": "statement", "name": "Bank UPI credits",
        "columns": {"date": "Txn Dt", "amount": "Credit Amt", "reference": "UTR No", "counterparty": "From"}})
    assert r.status_code == 200, r.text
    stmt_pid = r.json()["id"]

    # and a reconciliation runs on the two mapped files
    org = horizon["orgs"][0]["id"]
    deps = deposit_accounts(c, admin, org)
    _, rules = ids(c, admin, cid)
    r = c.post(f"/api/clients/{cid}/reco-sessions", headers=admin, json={
        "name": "Mapped layouts", "org_id": org, "input_type": "A", "ruleset_id": rules["collections_vs_statement"],
        "left_upload_id": up2, "left_profile_id": billing_pid,
        "statements": [{"upload_id": st, "profile_id": stmt_pid, "modes": ["UPI"], "deposit_account_id": deps["Paytm - TBDS"]}]})
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    assert wait_ready(c, admin, sid)["status"] == "ready"
    rv = c.get(f"/api/reco-sessions/{sid}/review", headers=admin).json()
    assert {i["key"] for i in rv["invoices"]} == {"S-101", "S-102"}
    legs = {(l["reference"], l["mode"]): m for m in rv["matches"] for l in m["left"]}
    assert legs[("S-101", "UPI")]["right"][0]["reference"] == "UTR1"

    # a used layout is kept; an unused one can be deleted; edit keeps the id
    assert c.delete(f"/api/profiles/{billing_pid}", headers=admin).status_code == 400
    r = c.post(f"/api/clients/{cid}/layouts", headers=admin, json={**body, "name": "Sales register", "profile_id": billing_pid})
    assert r.status_code == 200 and r.json()["id"] == billing_pid
    assert c.delete(f"/api/reco-sessions/{sid}", headers=admin).status_code == 200
    assert c.delete(f"/api/profiles/{stmt_pid}", headers=admin).status_code == 200
    assert c.delete(f"/api/profiles/{billing_pid}", headers=admin).status_code == 200
    builtin = next(x["id"] for x in c.get("/api/profiles", headers=admin).json() if x["key"] == "payment_statement")
    assert c.delete(f"/api/profiles/{builtin}", headers=admin).status_code == 400


RAZORPAY = """id,amount,currency,status,order_id,invoice_id,international,method,amount_refunded,amount_transferred,refund_status,captured,description,card_id,card,bank,wallet,vpa,email,contact,notes,fee,tax,error_code,error_description,created_at,card_type,card_network,shopify_order_id
pay_T1,650,INR,captured,order_A,,0,upi,0,0,,1,,,,,,a@okx,buyer1@example.com,9.1E+11,"{""x"":1}",15.34,2.34,,,01-04-2026,,,sessA
pay_T2,650,INR,failed,order_B,,0,upi,0,0,,0,,,,,,,buyer2@example.com,9.1E+11,{},0,0,BAD_REQUEST_ERROR,timed out,01-04-2026,,,sessB
pay_T3,1200.5,INR,refunded,order_C,,0,card,1200.5,0,full,1,,,,,,,buyer3@example.com,9.1E+11,{},28.3,4.32,,,02-04-2026,debit,Visa,
pay_T4,300,INR,captured,order_D,,0,wallet,0,0,,1,QRv2 Payment,,,,,,,9.1E+11,{},7,1.07,,,03-04-2026,,,
"""


def test_razorpay_payments_export_reads_with_no_setup(c, admin, horizon):
    cid = horizon["id"]
    d = c.post(f"/api/clients/{cid}/uploads/{_upload(c, admin, cid, 'payments.csv', RAZORPAY.encode())}/detect", headers=admin).json()
    assert d["role"] == "statement" and d["fits"][0]["name"].startswith("Razorpay payments")
    assert d["fits"][0]["rows"] == 3 and Decimal(d["fits"][0]["total"]) == Decimal("2150.5")  # the failed payment is left out
    from app.ingest.builtins import PROFILES
    from app.ingest.parser import _parse_rows
    import csv
    rows = _parse_rows(list(csv.reader(io.StringIO(RAZORPAY))), next(p for p in PROFILES if p["key"] == "razorpay_payments")["config"])
    assert [(r.reference, r.date, r.payment_ref) for r in rows][0] == ("pay_T1", date(2026, 4, 1), "sessA")
    assert rows[0].counterparty == "buyer1@example.com" and rows[2].payment_ref is None and rows[2].description == "wallet"
    assert c.get("/api/reco-templates/razorpay", headers=admin).status_code == 200


def test_razorpay_settlements_report_is_a_bank_credit_list():
    import csv
    from app.ingest.builtins import PROFILES
    from app.ingest.parser import _parse_rows

    text = ("id,amount,status,fees,tax,utr,created_at,additional_utr\n"
            "setl_A1,6123.4,processed,0,0,AXISCN0000000001,02/04/2026 10:15:01,UTIBN00000000000000001\n"
            "setl_A2,99,failed,0,0,AXISCN0000000002,03/04/2026 10:15:01,\n")
    rows = _parse_rows(list(csv.reader(io.StringIO(text))), next(p for p in PROFILES if p["key"] == "razorpay_settlements")["config"])
    assert [(r.date, r.amount, r.reference, r.description) for r in rows] == [(date(2026, 4, 2), Decimal("6123.40"), "AXISCN0000000001", "setl_A1")]
