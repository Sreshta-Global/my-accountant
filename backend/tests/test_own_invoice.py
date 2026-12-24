"""A sales invoice the company raised itself, uploaded under Bills, is held as 'own sales invoice'."""

from app.bills.service import set_company_check
from app.models import Bill

OWN, CUST, SUPP = "29AABCA1234A1Z5", "27AAACN1111B1Z2", "29AABCP1234Q1Z5"


def bill(text, gstins, supplier=None):
    return Bill(source="upload", raw_text=text, supplier_name=supplier, vendor_gstin=next((g for g in gstins if g != OWN), None),
                extracted={"gstins": gstins})


def test_own_sales_invoice_held():
    t = f"ACME TRADERS PVT LTD\nGSTIN: {OWN}\nTAX INVOICE No 55\nBill To: Nova Retail\nGSTIN: {CUST}\nTotal 1180"
    b = bill(t, [OWN, CUST])
    set_company_check(b, {OWN}, {}, ["Acme Traders"])
    assert b.extracted["company_check"]["own_invoice"] and b.extracted["company_check"]["buyer_gstin"] == CUST


def test_supplier_name_is_own_company():
    b = bill("Invoice", [OWN, CUST], supplier="Acme Traders Private Limited")
    set_company_check(b, {OWN}, {}, ["Acme Traders"])
    assert b.extracted["company_check"]["own_invoice"]


def test_purchase_bill_not_held():
    t = f"PAPER MILLS\nGSTIN: {SUPP}\nTAX INVOICE\nBill To: Acme Traders\nGSTIN: {OWN}"
    b = bill(t, [SUPP, OWN], supplier="Paper Mills")
    set_company_check(b, {OWN}, {}, ["Acme Traders"])
    assert "company_check" not in b.extracted


def test_buyer_block_first_still_a_purchase():
    t = f"Billing Address: Acme Traders GSTIN {OWN}\nSold By: Paper Mills GSTIN {SUPP}"
    b = bill(t, [OWN, SUPP], supplier="Paper Mills")
    set_company_check(b, {OWN}, {}, ["Acme Traders"])
    assert "company_check" not in b.extracted
