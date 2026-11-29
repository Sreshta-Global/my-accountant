"""Sales: reading GSTR-1 (JSON and Excel), Word invoices, the customer on an invoice, and a folder batch end to end."""

import io
import json
import time
import zipfile

import openpyxl
from fastapi.testclient import TestClient

from app.bills.reader import read_file
from app.main import app
from app.sales import gstr1
from app.sales.service import customer_name, pos_from_text
from tests.test_bills import PW, text_pdf

OWN = "29AAKFH1234M1Z4"  # the GSTR-1 belongs to the Zoho tests' company
PILOT = "29AAKFP5555L1ZI"  # the folder test's own company
ACME = "27AABCA4321K1ZW"
NILA = "33AAFCN9876P1ZI"
MYSORE = "29AAECM1111D1Z2"


def itm(rt, txval, iamt=0, camt=0, samt=0):
    return {"num": 1, "itm_det": {"rt": rt, "txval": txval, "iamt": iamt, "camt": camt, "samt": samt, "csamt": 0}}


def gstr1_json() -> bytes:
    return json.dumps({"gstin": OWN, "fp": "102026", "b2b": [
        {"ctin": ACME, "inv": [
            {"inum": "S-099", "idt": "01-10-2026", "val": 590, "pos": "27", "rchrg": "N", "inv_typ": "R", "itms": [itm(18, 500, iamt=90)]},
            {"inum": "S-101", "idt": "05-10-2026", "val": 11800, "pos": "27", "rchrg": "N", "inv_typ": "R", "itms": [itm(18, 10000, iamt=1800)]}]},
        {"ctin": NILA, "inv": [
            {"inum": "S-102", "idt": "07-10-2026", "val": 2360, "pos": "33", "rchrg": "N", "inv_typ": "R",
             "itms": [itm(18, 1500, iamt=270), {"num": 2, "itm_det": {"rt": 18, "txval": 500, "iamt": 90, "csamt": 0}}]}]},
        {"ctin": MYSORE, "inv": [
            {"inum": "S-103", "idt": "09-10-2026", "val": 5900.4, "pos": "29", "rchrg": "N", "inv_typ": "R", "itms": [itm(18, 5000, camt=450, samt=450)]}]}],
        "b2cl": [{"pos": "27", "inv": [{"inum": "S-104", "idt": "10-10-2026", "val": 336000, "itms": [itm(12, 300000, iamt=36000)]}]}],
        "b2cs": [{"sply_ty": "INTRA", "rt": 5, "typ": "OE", "pos": "29", "txval": 12000, "camt": 300, "samt": 300, "csamt": 0}],
        "cdnr": [{"ctin": ACME, "nt": [{"ntty": "C", "nt_num": "CN-3", "nt_dt": "12-10-2026", "val": 1180, "pos": "27", "itms": [itm(18, 1000, iamt=180)]}]}],
        "exp": [{"exp_typ": "WOPAY", "inv": [{"inum": "E-1", "idt": "15-10-2026", "val": 50000, "itms": [itm(0, 50000)]}]}],
    }).encode()


def test_gstr1_json(tmp_path):
    p = tmp_path / "GSTR1_102026.json"
    p.write_bytes(gstr1_json())
    g = gstr1.parse_gstr1(p)
    assert g.gstin == OWN and g.period == "102026"
    by = {d.doc_no: d for d in g.invoices}
    assert set(by) == {"S-099", "S-101", "S-102", "S-103", "S-104"}
    assert by["S-102"].gstin == NILA and str(by["S-102"].taxable) == "2000.00" and by["S-102"].pos == "33"
    assert by["S-104"].gstin is None and by["S-104"].source == "B2CL" and by["S-104"].pos == "27"
    assert g.summaries == [{"pos": "29", "rate": 5.0, "taxable": "12000.00", "type": "INTRA"}]
    assert g.notes[0]["no"] == "CN-3" and g.notes[0]["type"] == "Credit note" and g.exports[0]["no"] == "E-1"


def test_gstr1_excel_offline_tool(tmp_path):
    """The offline tool's sheets: headers on row 4, the rate but no tax amounts, place of supply as '27-Maharashtra'."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "b2b,sez,de"
    ws.append(["Summary For B2B, SEZ, DE (4)"])
    ws.append(["No. of Recipients", "", "No. of Invoices"])
    ws.append([1, "", 2])
    ws.append(["GSTIN/UIN of Recipient", "Receiver Name", "Invoice Number", "Invoice date", "Invoice Value", "Place Of Supply", "Reverse Charge",
               "Applicable % of Tax Rate", "Invoice Type", "E-Commerce GSTIN", "Rate", "Taxable Value", "Cess Amount"])
    ws.append([ACME, "Acme Trading Pvt Ltd", "S-201", "03-Oct-2026", 2360, "27-Maharashtra", "N", "", "Regular B2B", "", 18, 1000, 0])
    ws.append([ACME, "Acme Trading Pvt Ltd", "S-201", "03-Oct-2026", 2360, "27-Maharashtra", "N", "", "Regular B2B", "", 18, 1000, 0])
    ws.append([MYSORE, "Mysore Mart", "S-202", "04-Oct-2026", 1050, "29-Karnataka", "N", "", "Regular B2B", "", 5, 1000, 0])
    b2cs = wb.create_sheet("b2cs")
    b2cs.append(["Summary For B2CS(7)"])
    b2cs.append([])
    b2cs.append([])
    b2cs.append(["Type", "Place Of Supply", "Applicable % of Tax Rate", "Rate", "Taxable Value", "Cess Amount", "E-Commerce GSTIN"])
    b2cs.append(["OE", "29-Karnataka", "", 18, 4000, 0, ""])
    hsn = wb.create_sheet("hsn")
    hsn.append(["HSN", "Description", "Total Value"])
    p = tmp_path / "gstr1_offline.xlsx"
    wb.save(p)
    g = gstr1.parse_gstr1(p)
    by = {d.doc_no: d for d in g.invoices}
    assert set(by) == {"S-201", "S-202"}
    assert str(by["S-201"].taxable) == "2000.00" and by["S-201"].pos == "27" and by["S-201"].party == "Acme Trading Pvt Ltd"
    assert by["S-201"].lines[0]["rate"] == 18.0 and str(by["S-201"].total) == "2360.00"
    assert g.summaries == [{"pos": "29", "rate": 18.0, "taxable": "4000.00", "type": "OE"}]


def docx(paragraphs: list[str], table: list[list[str]]) -> bytes:
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    p = lambda t: f"<w:p><w:r><w:t xml:space=\"preserve\">{t}</w:t></w:r></w:p>"
    rows = "".join("<w:tr>" + "".join(f"<w:tc>{p(c)}</w:tc>" for c in r) + "</w:tr>" for r in table)
    xml = f'<?xml version="1.0" encoding="UTF-8"?><w:document {w}><w:body>{"".join(p(t) for t in paragraphs)}<w:tbl>{rows}</w:tbl></w:body></w:document>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


WORD_INVOICE = (["TAX INVOICE", "Pilot Client LLP", f"GSTIN: {PILOT}", "Invoice No: S-301", "Invoice Date: 20-10-2026",
                 "Bill To:", "Nila Foods Pvt Ltd", f"GSTIN: {NILA}", "Place of Supply: 33-Tamil Nadu"],
                [["Description", "SAC", "Amount"], ["Accounting services October", "998221", "20,000.00"],
                 ["Taxable Value", "", "20,000.00"], ["IGST @ 18%", "", "3,600.00"], ["Grand Total", "", "23,600.00"]])


def test_word_invoice_and_customer(tmp_path):
    p = tmp_path / "inv.docx"
    p.write_bytes(docx(*WORD_INVOICE))
    rr = read_file(p, "inv.docx")
    assert rr.method == "text" and "Nila Foods Pvt Ltd" in rr.text and "Grand Total  23,600.00" in rr.text
    lines = [l for l in rr.text.splitlines() if l.strip()]
    assert customer_name(lines, {"pilot", "client"}) == "Nila Foods Pvt Ltd"
    assert pos_from_text(rr.text) == "33"
    assert customer_name(["Billed To : M/s. Acme Trading Pvt Ltd      Ship To: Warehouse 4"], set()) == "Acme Trading Pvt Ltd"
    assert pos_from_text("Place of Supply : Karnataka") == "29"
    bad = tmp_path / "x.docx"
    bad.write_bytes(b"not a zip")
    assert read_file(bad, "x.docx").method == "none"


PDF_INVOICE = f"""TAX INVOICE
PILOT CLIENT LLP
GSTIN: {PILOT}
Invoice No: S-302           Invoice Date: 22-10-2026
Bill To: Acme Trading Pvt Ltd
GSTIN: {ACME}
Description                  HSN      Amount
Office chairs                9401     10,000.00
                     Taxable Value    10,000.00
                     IGST @ 18%        1,800.00
                     Grand Total      11,800.00
For PILOT CLIENT LLP
Authorised Signatory"""


def test_folder_of_invoices():
    c = TestClient(app)
    h = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": "admin@sreshta.local", "password": PW}).json()["token"]}
    cid = c.post("/api/admin/clients", headers=h, json={"name": "Pilot Client LLP", "gstin": PILOT}).json()["id"]
    oid = c.post(f"/api/admin/clients/{cid}/orgs", headers=h, json={"name": "Pilot (Zoho Books)"}).json()["id"]
    files = [("files", ("S-302.pdf", text_pdf(PDF_INVOICE), "application/pdf")),
             ("files", ("S-301.docx", docx(*WORD_INVOICE), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
             ("files", ("old.doc", b"\xd0\xcf\x11\xe0", "application/msword")), ("files", ("notes.txt", b"x", "text/plain"))]
    r = c.post(f"/api/clients/{cid}/sales-batches", headers=h, data={"org_id": str(oid), "name": "Oct sales"}, files=files)
    assert r.status_code == 200, r.text
    for _ in range(300):
        b = c.get(f"/api/sales-batches/{r.json()['id']}", headers=h).json()
        if b["status"] in ("ready", "failed"):
            break
        time.sleep(0.1)
    assert b["status"] == "ready", b
    assert b["stats"]["ignored"] == ["notes.txt"] and b["stats"]["invoices"] == 3
    rv = c.get(f"/api/sales-batches/{b['id']}/review", headers=h).json()
    by = {x["filename"]: x for x in rv["invoices"]}
    pdf, word, old = by["S-302.pdf"], by["S-301.docx"], by["old.doc"]
    assert (pdf["invoice_no"], pdf["invoice_date"], pdf["customer_name"], pdf["customer_gstin"]) == ("S-302", "2026-10-22", "Acme Trading Pvt Ltd", ACME)
    assert pdf["place_of_supply"] == "27" and pdf["inter_state"] is True and pdf["kind"] == "B2B"
    assert pdf["lines"] == [{"taxable": "10000.00", "rate": "18"}] and pdf["total"] == "11800.00"
    assert pdf["extracted"]["hsn"] == ["9401"]
    assert (word["invoice_no"], word["customer_name"], word["customer_gstin"], word["place_of_supply"]) == ("S-301", "Nila Foods Pvt Ltd", NILA, "33")
    assert word["total"] == "23600.00" and word["inter_state"] is True
    assert old["read_quality"] == "unread" and any(".docx" in w for w in old["warnings"])
    # no customers yet (the org isn't linked to Zoho): the customer is what's left to pick
    assert any("customer" in p for p in pdf["problems"]) and any("income account" in p for p in pdf["problems"])
    assert c.get(f"/api/sales-invoices/{pdf['id']}/file", headers=h).status_code == 200
    # the client's own GSTIN is never taken as the customer's
    assert all(x["customer_gstin"] != PILOT for x in rv["invoices"])
    # a second upload of the same file is flagged as a duplicate
    r2 = c.post(f"/api/clients/{cid}/sales-batches", headers=h, data={"org_id": str(oid)},
                files=[("files", ("again.pdf", text_pdf(PDF_INVOICE), "application/pdf"))])
    for _ in range(300):
        b2 = c.get(f"/api/sales-batches/{r2.json()['id']}", headers=h).json()
        if b2["status"] in ("ready", "failed"):
            break
        time.sleep(0.1)
    (again,) = c.get(f"/api/sales-batches/{b2['id']}/review", headers=h).json()["invoices"]
    assert again["duplicate_of"] == pdf["id"]
    assert c.delete(f"/api/sales-invoices/{again['id']}", headers=h).json() == {"ok": True}
