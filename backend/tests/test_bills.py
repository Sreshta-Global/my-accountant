"""Bills: reading text PDFs, scans and photos, vendor/account proposals, duplicates, approval and Zoho sheets."""

import csv
import io
import shutil
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.bills.extract import extract
from app.main import app

PW = "ChangeMe-2026!"
HAS_OCR = shutil.which("tesseract") is not None
BUYER = "29AAHFH4321K1Z9"  # Horizon (test_zoho uses its own company GSTIN)

ELECTRICAL = f"""TAX INVOICE
SRI GANESH ELECTRICALS
No 12, 3rd Cross, Jayanagar, Bengaluru 560011
GSTIN: 29ABCDE1234F1ZW
Invoice No.: SGE/245/25-26          Invoice Date: 14-10-2026
Bill To: Pilot Client LLP   GSTIN: {BUYER}
Sl  Description                    HSN     Amount
1   Repair of electrical fittings  9987    8,500.00
2   Wiring labour                  9954    1,500.00
                         Taxable Value    10,000.00
                         CGST @ 9%           900.00
                         SGST @ 9%           900.00
                         Grand Total      11,800.00
For SRI GANESH ELECTRICALS
Authorised Signatory"""

PRINTER = f"""TAX INVOICE
QUICK PRINT HOUSE
GSTIN 29PQRST6789K1ZS
Bill to GSTIN {BUYER}
Invoice No: QP-1102
Date: 02/10/2026
Visiting cards printing
Taxable Value 2,000.00
CGST 6% 120.00
SGST 6% 120.00
Total 2,240.00"""

CAFE = """HOTEL ANNAPOORNA
Bill No: 7781
Date: 05-10-2026
Meals for staff meeting
Sub Total 1,000.00
CGST 2.5% 25.00
SGST 2.5% 25.00
Grand Total 1,050.00"""

SHEET_BILL = f"""Tax Invoice,,
Cloud Hosting Co,,
GSTIN,27AAJCA1234B1Z9,
Bill to GSTIN,{BUYER},
Invoice Number,CH-2026-889,
Invoice Date,2026-10-03,
Description,Hosting October,
Subtotal,2500.00,
IGST 18%,450.00,
Total Amount,2950.00,
"""

VENDORS = """Contact ID,Display Name,Company Name,GST Treatment,GST Identification Number (GSTIN),Status
4001,Sri Ganesh Electricals,Sri Ganesh Electricals,Registered Business - Regular,29ABCDE1234F1ZW,Active
4002,Cloud Hosting Co,Cloud Hosting Company Pvt Ltd,Registered Business - Regular,27AAJCA1234B1Z9,Active
4003,Old Vendor,,,,Inactive
"""

COA = """Account ID,Account Name,Account Code,Description,Account Type,Account Status,Currency,Parent Account
2001,HDFC Current A/c,,,Bank,Active,INR,
2002,Paytm - TBDS,,,Bank,Active,INR,
2003,Undeposited Funds,,,Cash,Active,INR,
2004,Petty Cash,,,Cash,Active,INR,
2010,Bank Fees and Charges,,,Expense,Active,INR,
2011,Salaries and Employee Wages,,,Expense,Active,INR,
2012,Rent Expense,,,Expense,Active,INR,
2013,Interest Income,,,Other Income,Active,INR,
2014,Sales,,,Income,Active,INR,
2015,Repairs and Maintenance,,,Expense,Active,INR,
2016,Printing and Stationery,,,Expense,Active,INR,
2017,IT and Internet Expenses,,,Expense,Active,INR,
2018,Staff Welfare,,,Expense,Active,INR,
"""


# ---- files ---------------------------------------------------------------------------
def text_pdf(text: str) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    cv = canvas.Canvas(buf, pagesize=A4)
    y = 800
    for line in text.splitlines():
        cv.setFont("Courier", 10)
        cv.drawString(40, y, line)
        y -= 16
    cv.save()
    return buf.getvalue()


def image(text: str):
    from PIL import Image, ImageDraw, ImageFont

    lines = text.splitlines()
    im = Image.new("RGB", (1400, 80 + 52 * len(lines)), "white")
    d = ImageDraw.Draw(im)
    font = ImageFont.load_default(size=34)
    for i, line in enumerate(lines):
        d.text((40, 40 + 52 * i), line, fill="black", font=font)
    return im


def scanned_pdf(text: str) -> bytes:
    buf = io.BytesIO()
    image(text).save(buf, format="PDF", resolution=150)
    return buf.getvalue()


def jpg(text: str) -> bytes:
    buf = io.BytesIO()
    image(text).save(buf, format="JPEG", quality=92)
    return buf.getvalue()


# ---- pure ----------------------------------------------------------------------------
def test_extract_reads_a_gst_bill():
    ex = extract(ELECTRICAL)
    assert ex.gstins == ["29ABCDE1234F1ZW", BUYER]
    assert (ex.bill_no, ex.bill_date, ex.taxable, ex.cgst, ex.sgst, ex.total, ex.rate, ex.inter_state) == (
        "SGE/245/25-26", "2026-10-14", "10000.00", "900.00", "900.00", "11800.00", "18", False)
    assert ex.supplier_name == "SRI GANESH ELECTRICALS"
    assert ex.checks == []


def test_extract_inter_state_and_round_off():
    ex = extract("ACME\nInvoice # A-77\nDated 3 Oct 2026\nTaxable Amount 1,000.50\nIGST 18% 180.09\nRound Off 0.41\nInvoice Total 1,181.00")
    assert (ex.bill_no, ex.bill_date, ex.igst, ex.total, ex.round_off, ex.rate, ex.inter_state) == (
        "A-77", "2026-10-03", "180.09", "1181.00", "0.41", "18", True)
    # Amounts that don't add up are flagged, not hidden
    bad = extract("X\nInvoice No 5\nDate 01/10/2026\nTaxable Value 1,000.00\nCGST 9% 90.00\nSGST 9% 90.00\nGrand Total 1,500.00")
    assert any("add up" in c for c in bad.checks)


DISCOUNTED = """TAX INVOICE
ACME TRADERS
GSTIN: 29ABCDE1234F1ZW
Invoice No.: AT/77          Invoice Date: 14-10-2026
Sub Total        10,000.00
Less: Discount 5%   500.00
Taxable Value     9,500.00
CGST @ 9%           855.00
SGST @ 9%           855.00
Grand Total      11,210.00"""

FREIGHT_RCM = """TAX INVOICE
SAFE MOVERS
GSTIN: 29ABCDE1234F1ZW
Invoice No.: SM-9   Date: 01-11-2026
Freight charges  20,000.00
Taxable Value 20,000.00
IGST @ 5% 1,000.00
Reverse Charge: Yes
Total 20,000.00
TDS u/s 194C @ 2% 400.00"""


def test_extract_discount_rcm_and_tds_on_purchase_bills():
    ex = extract(DISCOUNTED, purchase=True)
    # the line keeps its amount before the discount (as Zoho's item rate); the discount comes off before GST
    assert (ex.taxable, ex.discount, ex.discount_percent, ex.discount_after_tax, ex.rate, ex.total) == (
        "10000.00", "500.00", "5", False, "18", "11210.00")
    assert ex.checks == []
    ex = extract(FREIGHT_RCM, purchase=True)
    assert (ex.reverse_charge, ex.taxable, ex.rate, ex.total, ex.tds, ex.tds_rate) == (True, "20000.00", "5", "20000.00", "400.00", "2")
    # sales invoices are read as before: no discount or reverse charge logic
    assert extract(DISCOUNTED).discount is None


def test_amounts_with_discount_and_reverse_charge():
    from decimal import Decimal as D

    from app.bills.service import amounts
    from app.models import Bill

    b = Bill(lines=[{"taxable": "6000.00", "rate": "18"}, {"taxable": "4000.00", "rate": "18"}], cess=D(0), adjustment=D(0),
             discount=D(0), discount_percent=D(5), discount_before_tax=True, extracted={}, source="upload")
    a = amounts(b)
    assert (a["sub_total"], a["discount"], a["taxable"], a["tax"], a["total"]) == (D("10000.00"), D("500.00"), D("9500.00"), D("1710.00"), D("11210.00"))
    b.discount_before_tax = False  # a cash discount after tax: GST on the full amount, 5% off the total
    a = amounts(b)
    assert (a["taxable"], a["tax"], a["total"]) == (D("10000.00"), D("1800.00"), D("11210.00"))
    b = Bill(lines=[{"taxable": "1000.00", "rate": "18", "discount": "100.00"}], cess=D(0), adjustment=D(0), discount=D(0),
             discount_before_tax=True, extracted={}, source="upload", reverse_charge_set=True)
    a = amounts(b)  # reverse charge: GST is worked out but not payable to the supplier
    assert (a["taxable"], a["tax"], a["total"]) == (D("900.00"), D("162.00"), D("900.00"))


# ---- API -----------------------------------------------------------------------------
@pytest.fixture(scope="module")
def c():
    return TestClient(app)


def login(c, email):
    r = c.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def admin(c):
    return login(c, "admin@sreshta.local")


@pytest.fixture(scope="module")
def staff(c):
    return login(c, "staff@sreshta.local")


@pytest.fixture(scope="module")
def ctx(c, admin):
    me = c.get("/api/auth/me", headers=admin).json()
    (cl,) = [x for x in me["clients"] if x["name"] == "Horizon Tech Trading LLP"]
    org_id = cl["orgs"][0]["id"]
    url = f"/api/admin/orgs/{org_id}/deposit-accounts"
    prev = c.post(f"{url}/chart-of-accounts", headers=admin, files={"file": ("coa.csv", COA.encode(), "text/csv")}).json()
    assert c.post(f"{url}/import", headers=admin, json={"upload_id": prev["upload_id"], "names": ["HDFC Current A/c", "Petty Cash"]}).status_code == 200
    deps = {d["name"]: d["id"] for d in c.get(url, headers=admin).json()}
    ledgers = {a["name"]: a["id"] for a in c.get(f"/api/admin/orgs/{org_id}/ledger-accounts", headers=admin).json()}
    # the company's own GSTIN is entered once (never guessed from uploads)
    g = c.get(f"/api/orgs/{org_id}/company-gstin", headers=admin).json()
    assert g["gstin"] is None and g["can_edit"]
    staff = login(c, "staff@sreshta.local")
    assert c.put(f"/api/clients/{cl['id']}/gstin", headers=staff, json={"gstin": BUYER}).status_code == 403
    assert c.put(f"/api/clients/{cl['id']}/gstin", headers=admin, json={"gstin": "29AAHFH4321K1Z0"}).status_code == 400  # check digit
    assert c.put(f"/api/clients/{cl['id']}/gstin", headers=admin, json={"gstin": BUYER.lower()}).json()["gstin"] == BUYER
    return {"client": cl["id"], "org": org_id, "deps": deps, "ledgers": ledgers}


def test_vendor_list_import(c, admin, staff, ctx):
    r = c.post(f"/api/orgs/{ctx['org']}/vendors/import", headers=staff, files={"file": ("Vendors.csv", VENDORS.encode(), "text/csv")})
    assert r.status_code == 200, r.text
    assert r.json()["with_gstin"] == 2
    vs = {v["name"]: v for v in c.get(f"/api/orgs/{ctx['org']}/vendors", headers=admin).json()}
    assert vs["Sri Ganesh Electricals"]["gstin"] == "29ABCDE1234F1ZW" and not vs["Old Vendor"]["is_active"]
    bad = c.post(f"/api/orgs/{ctx['org']}/vendors/import", headers=staff, files={"file": ("x.csv", b"a,b\n1,2\n", "text/csv")})
    assert bad.status_code == 400


def wait_ready(c, h, bid):
    for _ in range(600):
        b = c.get(f"/api/bill-batches/{bid}", headers=h).json()
        if b["status"] in ("ready", "failed"):
            return b
        time.sleep(0.1)
    raise AssertionError("batch did not finish")


@pytest.fixture(scope="module")
def batch(c, staff, ctx):
    test_vendor_list_import  # vendors must exist first (module order)
    pdf = text_pdf(ELECTRICAL)
    files = [
        ("files", ("ganesh.pdf", pdf, "application/pdf")),
        ("files", ("ganesh copy.pdf", pdf, "application/pdf")),
        ("files", ("printer-scan.pdf", scanned_pdf(PRINTER), "application/pdf")),
        ("files", ("cafe.jpg", jpg(CAFE), "image/jpeg")),
        ("files", ("hosting.csv", SHEET_BILL.encode(), "text/csv")),
        ("files", ("notes.docx", b"not a bill", "application/octet-stream")),
    ]
    r = c.post(f"/api/clients/{ctx['client']}/bill-batches", headers=staff, data={"org_id": str(ctx["org"]), "name": "Oct bills"}, files=files)
    assert r.status_code == 200, r.text
    b = wait_ready(c, staff, r.json()["id"])
    assert b["status"] == "ready", b
    assert b["stats"]["ignored"] == ["notes.docx"]
    return b["id"]


def _review(c, h, bid):
    rv = c.get(f"/api/bill-batches/{bid}/review", headers=h).json()
    return rv, {x["filename"]: x for x in rv["bills"]}


def _body(bill, **kw):
    keys = ("vendor_id", "account_id", "paid_through_id", "bill_no", "bill_date", "due_date", "inter_state", "lines", "cess", "adjustment",
            "total", "notes", "duplicate_ok")
    return {**{k: bill[k] for k in keys}, **kw}


def test_read_and_propose(c, staff, ctx, batch):
    rv, by = _review(c, staff, batch)
    vendors = {v["name"]: v["id"] for v in rv["vendors"]}
    g = by["ganesh.pdf"]
    assert g["read_method"] == "text" and g["read_quality"] == "good"
    assert (g["bill_no"], g["bill_date"], g["total"], g["vendor_gstin"]) == ("SGE/245/25-26", "2026-10-14", "11800.00", "29ABCDE1234F1ZW")
    # every item line comes, with its own description, HSN/SAC and account
    assert [(x["taxable"], x["rate"], x["description"], x["hsn"]) for x in g["lines"]] == [
        ("8500.00", "18", "Repair of electrical fittings", "9987"), ("1500.00", "18", "Wiring labour", "9954")]
    assert g["inter_state"] is False
    assert {x["account_id"] for x in g["lines"]} == {ctx["ledgers"]["Repairs and Maintenance"]}
    assert len(g["suggestion"]["lines"]) == 2 and all("HSN/SAC" in x["reason"] for x in g["suggestion"]["lines"])
    assert g["vendor_id"] == vendors["Sri Ganesh Electricals"] and g["suggestion"]["vendor"]["score"] == 95
    assert g["account_id"] == ctx["ledgers"]["Repairs and Maintenance"] and g["target"] == "bill"
    assert g["problems"] == []
    # the same file twice is caught
    dup = by["ganesh copy.pdf"]
    assert dup["duplicate_of"] == g["id"] and any("duplicate" in p for p in dup["problems"])
    # spreadsheet bill: inter-state, vendor by GSTIN, the buyer's GSTIN is never taken as the seller
    h = by["hosting.csv"]
    assert h["read_method"] == "sheet" and h["vendor_gstin"] == "27AAJCA1234B1Z9" and h["inter_state"] is True
    assert h["vendor_id"] == vendors["Cloud Hosting Co"] and h["total"] == "2950.00"


@pytest.mark.skipif(not HAS_OCR, reason="Tesseract not installed")
def test_scans_and_photos_are_read_with_ocr(c, staff, batch):
    _, by = _review(c, staff, batch)
    p, cafe = by["printer-scan.pdf"], by["cafe.jpg"]
    assert p["read_method"] == "ocr" and p["total"] == "2240.00" and p["bill_no"] == "QP-1102"
    assert p["lines"] == [{"taxable": "2000.00", "rate": "12"}]
    assert cafe["read_method"] == "ocr" and cafe["total"] == "1050.00" and cafe["bill_date"] == "2026-10-05"
    # no GSTIN, no vendor: goes to Zoho as an expense
    assert cafe["vendor_id"] is None and cafe["target"] == "expense"
    assert any("Paid Through" in x for x in cafe["problems"])


def test_edit_validate_approve(c, admin, staff, ctx, batch):
    rv, by = _review(c, staff, batch)
    g, dup, cafe = by["ganesh.pdf"], by["ganesh copy.pdf"], by["cafe.jpg"]
    # staff may prepare but not approve
    assert c.post(f"/api/bills/{g['id']}/approve", headers=staff).status_code == 403
    # a vendor from another list is refused
    assert c.put(f"/api/bills/{g['id']}", headers=staff, json=_body(g, vendor_id=999999)).status_code == 400
    # totals that don't add up block approval
    r = c.put(f"/api/bills/{g['id']}", headers=staff, json=_body(g, total="12000.00"))
    assert any("add up" in p for p in r.json()["problems"])
    assert c.post(f"/api/bills/{g['id']}/approve", headers=admin).status_code == 400
    c.put(f"/api/bills/{g['id']}", headers=staff, json=_body(g))
    r = c.post(f"/api/bills/{g['id']}/approve", headers=admin)
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert c.put(f"/api/bills/{g['id']}", headers=staff, json=_body(g)).status_code == 409
    # the duplicate is skipped
    assert c.post(f"/api/bills/{dup['id']}/skip", headers=staff, json={"note": "same bill twice"}).json()["status"] == "skipped"
    # expense without vendor: Paid Through and the account are picked from lists
    fixed = _body(cafe, paid_through_id=ctx["deps"]["Petty Cash"], account_id=ctx["ledgers"]["Staff Welfare"],
                  bill_no=cafe["bill_no"] or "7781", bill_date="2026-10-05", total="1050.00", lines=[{"taxable": "1000.00", "rate": "5"}])
    r = c.put(f"/api/bills/{cafe['id']}", headers=staff, json=fixed)
    assert r.json()["problems"] == [], r.json()
    # bulk: approves only drafts with nothing left to fix
    r = c.post(f"/api/bill-batches/{batch}/approve-ready", headers=admin, json={})
    assert r.status_code == 200 and r.json()["approved"] >= 2
    _, by = _review(c, admin, batch)
    assert by["cafe.jpg"]["status"] == "approved" and by["hosting.csv"]["status"] == "approved"


@pytest.mark.skipif(not HAS_OCR, reason="Tesseract not installed: the printer bill is a scan")
def test_learning_proposes_next_time(c, staff, ctx, batch):
    # A new batch with the printer bill: once approved with a vendor-less mapping, the account is remembered by GSTIN
    _, by = _review(c, staff, batch)
    p = by["printer-scan.pdf"]
    if p["status"] == "draft":
        body = _body(p, paid_through_id=ctx["deps"]["HDFC Current A/c"], account_id=ctx["ledgers"]["Printing and Stationery"],
                     bill_no="QP-1102", bill_date="2026-10-02", total="2240.00", lines=[{"taxable": "2000.00", "rate": "12"}])
        assert c.put(f"/api/bills/{p['id']}", headers=staff, json=body).json()["problems"] == []
        admin = login(c, "admin@sreshta.local")
        assert c.post(f"/api/bills/{p['id']}/approve", headers=admin).status_code == 200
    r = c.post(f"/api/clients/{ctx['client']}/bill-batches", headers=staff, data={"org_id": str(ctx["org"])},
               files=[("files", ("qp-1150.pdf", text_pdf(PRINTER.replace("QP-1102", "QP-1150")), "application/pdf"))])
    b2 = wait_ready(c, staff, r.json()["id"])
    _, by2 = _review(c, staff, b2["id"])
    nxt = by2["qp-1150.pdf"]
    assert nxt["account_id"] == ctx["ledgers"]["Printing and Stationery"] and nxt["suggestion"]["account"]["score"] == 90
    assert nxt["paid_through_id"] == ctx["deps"]["HDFC Current A/c"] and nxt["duplicate_of"] is None


AMAZON = """Tax Invoice/Bill of Supply/Cash Memo
(Original for Recipient)
Sold By : Billing Address :
CLICKTECH RETAIL PRIVATE LIMITED   Sreshta Business Finance Advisory LLP
GMR Airport City, Survey No. 99/1, Hyderabad
GST Registration No: 29ABCDE1234F1ZW
Invoice Number : HYD8-1670704
Invoice Date : 12.11.2026
Sl  Description                    HSN     Amount
1   USB keyboard                   8471    2,608.47
                         Taxable Value     2,608.47
                         CGST @ 9%           234.76
                         SGST @ 9%           234.77
                         Grand Total       3,078.00"""


def test_bill_naming_another_company(c, admin, staff, ctx):
    """No buyer GSTIN on the bill, but another of the firm's companies is named on it, and not this one."""
    other = c.post("/api/admin/clients", headers=admin, json={"name": "Sreshta Business Finance Advisory LLP"}).json()["id"]
    c.post(f"/api/admin/clients/{other}/orgs", headers=admin, json={"name": "Sreshta Business Finance Advisory LLP (Zoho Books)"})
    r = c.post(f"/api/clients/{ctx['client']}/bill-batches", headers=staff, data={"org_id": str(ctx["org"]), "name": "Amazon"},
               files=[("files", ("invoice Amazon.pdf", text_pdf(AMAZON), "application/pdf"))])
    b = wait_ready(c, staff, r.json()["id"])
    (x,) = _review(c, admin, b["id"])[0]["bills"]
    assert x["supplier_name"] == "CLICKTECH RETAIL PRIVATE LIMITED"  # not the "Billing Address" label, nor the buyer beside it
    cc = x["company_check"]
    assert cc and cc["client_name"] == "Sreshta Business Finance Advisory LLP" and cc["buyer_gstin"] is None
    assert any("names Sreshta Business Finance Advisory LLP" in p for p in x["problems"])
    assert c.post(f"/api/bills/{x['id']}/skip", headers=staff, json={}).status_code == 200


def test_company_not_registered_under_gst(c, admin, staff, ctx):
    """No GSTIN of its own: bills are checked by the company's name, and GST is part of the cost."""
    from types import SimpleNamespace
    from app.export import zoho_bills as zb

    cid = c.post("/api/admin/clients", headers=admin, json={"name": "Small Shop Traders"}).json()["id"]
    oid = c.post(f"/api/admin/clients/{cid}/orgs", headers=admin, json={"name": "Small Shop Traders (Zoho Books)"}).json()["id"]
    sid = next(u["id"] for u in c.get("/api/admin/users", headers=admin).json() if u["email"] == "staff@sreshta.local")
    c.put(f"/api/admin/users/{sid}/grants", headers=admin, json={"client_id": cid, "permissions": ["bills:view", "bills:prepare"]})
    assert c.put(f"/api/clients/{cid}/gstin", headers=staff, json={"unregistered": True}).status_code == 403
    r = c.put(f"/api/clients/{cid}/gstin", headers=admin, json={"unregistered": True}).json()
    assert r["unregistered"] is True and c.get(f"/api/orgs/{oid}/company-gstin", headers=staff).json()["unregistered"] is True
    ours = ELECTRICAL.replace(f"Bill To: Pilot Client LLP   GSTIN: {BUYER}", "Bill To: Small Shop Traders, Jayanagar").replace("SGE/245", "SGE/300")
    files = [("files", ("horizons.pdf", text_pdf(ELECTRICAL), "application/pdf")), ("files", ("ours.pdf", text_pdf(ours), "application/pdf")),
             ("files", ("receipt.pdf", text_pdf(ours.replace("Bill To: Small Shop Traders, Jayanagar", "Cash sale").replace("SGE/300", "SGE/301")), "application/pdf"))]
    b = wait_ready(c, staff, c.post(f"/api/clients/{cid}/bill-batches", headers=staff, data={"org_id": str(oid)}, files=files).json()["id"])
    by = _review(c, staff, b["id"])[1]
    h, o, rc = by["horizons.pdf"], by["ours.pdf"], by["receipt.pdf"]
    # made out to another company's GSTIN: held, naming it
    assert h["company_check"]["buyer_gstin"] == BUYER and h["company_check"]["client_name"] == "Horizon Tech Trading LLP"
    assert any("not registered under GST" in p for p in h["problems"])
    # names this company: fine, and no GSTIN is asked for
    assert o["company_check"] is None and not any("GSTIN" in p for p in o["problems"]) and o["gst_cost"] is True
    # names no one: a note to check, not a hold
    assert rc["company_check"] is None and any("isn't seen on this bill" in w for w in rc["warnings"])
    assert not any("isn't seen" in p for p in rc["problems"])
    # a GSTR-2B can't be uploaded for it
    r = c.post(f"/api/clients/{cid}/bill-batches", headers=staff, data={"org_id": str(oid), "source": "gstr2b"},
               files=[("files", ("x.json", b'{"data": {"gstin": "29AAKFH1234M1Z4"}}', "application/json"))])
    assert r.status_code == 400 and "not registered under GST" in r.json()["detail"]
    # the sheet carries each line with its GST in the amount, and no tax
    bill = SimpleNamespace(vendor_id=1, bill_date=__import__("datetime").date(2026, 10, 14), due_date=None, bill_no="SGE/300", inter_state=False,
                           lines=[{"taxable": "8500.00", "rate": "18", "account_id": 1}, {"taxable": "1500.00", "rate": "18"}],
                           account_id=1, adjustment=0, cess=0, notes="", tds_tax_id=None, supplier_name="x", filename="x.pdf", vendor_gstin=None)
    rows = zb.bill_rows([bill], {1: SimpleNamespace(name="V", gst_treatment=None, gstin=None)}, {1: SimpleNamespace(name="Repairs")}, gst_cost=True)
    assert [(x["Rate"], x["Tax Name"]) for x in rows] == [("10030.00", ""), ("1770.00", "")]


def test_export_sheets_and_files(c, admin, staff, batch):
    prev = c.get(f"/api/bill-batches/{batch}/export-preview", headers=admin).json()["sheets"]
    assert prev["bills"]["count"] == 2 and prev["expenses"]["count"] >= 1
    assert c.post(f"/api/bill-batches/{batch}/export", headers=staff, json={"kind": "bills", "format": "csv"}).status_code == 403
    r = c.post(f"/api/bill-batches/{batch}/export", headers=admin, json={"kind": "bills", "format": "csv"})
    assert r.status_code == 200 and r.json()["count"] == 2
    data = c.get(f"/api/bill-exports/{r.json()['id']}/download", headers=admin).content.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(data)))
    g, g2 = [x for x in rows if x["Bill Number"] == "SGE/245/25-26"]  # one row per item line
    assert (g["Vendor Name"], g["Account"], g["Rate"], g["Tax Name"], g["Source of Supply"]) == (
        "Sri Ganesh Electricals", "Repairs and Maintenance", "8500.00", "GST18", "KA")
    assert (g["Description"], g["HSN/SAC"], g2["Description"], g2["Rate"]) == ("Repair of electrical fittings", "9987", "Wiring labour", "1500.00")
    h = next(x for x in rows if x["Bill Number"] == "CH-2026-889")
    assert h["Tax Name"] == "IGST18" and h["Source of Supply"] == "MH"
    # nothing goes twice
    assert c.post(f"/api/bill-batches/{batch}/export", headers=admin, json={"kind": "bills", "format": "csv"}).status_code == 400
    r = c.post(f"/api/bill-batches/{batch}/export", headers=admin, json={"kind": "expenses", "format": "xlsx"})
    assert r.status_code == 200
    r = c.post(f"/api/bill-batches/{batch}/export", headers=admin, json={"kind": "files"})
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/bill-exports/{r.json()['id']}/download", headers=admin).content))
    names = z.namelist()
    assert "index.csv" in names and "Bill_SGE-245-25-26_Sri-Ganesh-Electricals.pdf" in names
    assert not any("copy" in n for n in names)  # skipped duplicate is not attached
    _, by = _review(c, admin, batch)
    assert by["ganesh.pdf"]["status"] == "exported"
    assert c.post(f"/api/bills/{by['ganesh.pdf']['id']}/reopen", headers=admin).status_code == 409
    f = c.get(f"/api/bills/{by['ganesh.pdf']['id']}/file", headers=staff)
    assert f.status_code == 200 and f.headers["content-type"] == "application/pdf"
    ev = c.get("/api/audit", headers=admin, params={"limit": 200}).json()["events"]
    acts = {e["action"] for e in ev}
    assert {"vendors.import", "bills.create", "bills.read", "bill.update", "bill.approve", "bill.skip", "bills.export"} <= acts


def test_delete_whole_batch(c, admin, staff, ctx):
    r = c.post(f"/api/clients/{ctx['client']}/bill-batches", headers=staff, data={"org_id": str(ctx["org"]), "name": "To delete"},
               files=[("files", ("invoice Amazon.pdf", text_pdf(AMAZON), "application/pdf"))])
    b = wait_ready(c, staff, r.json()["id"])
    (x,) = _review(c, admin, b["id"])[0]["bills"]
    from app.core.db import session_factory, set_tenant
    from app.models import Bill
    with session_factory()() as db:  # a bill already in Zoho keeps the batch
        set_tenant(db, None, True)
        db.get(Bill, x["id"]).status = "posted"
        db.commit()
    r = c.delete(f"/api/bill-batches/{b['id']}", headers=staff)
    assert r.status_code == 409 and "already posted" in r.json()["detail"]
    with session_factory()() as db:
        set_tenant(db, None, True)
        db.get(Bill, x["id"]).status = "approved"
        db.commit()
    r = c.delete(f"/api/bill-batches/{b['id']}", headers=staff)
    assert r.status_code == 200 and r.json()["deleted"] == 1
    assert c.get(f"/api/bill-batches/{b['id']}", headers=staff).status_code == 404
