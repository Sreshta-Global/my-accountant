from datetime import date
from decimal import Decimal

from app.ingest.builtins import PROFILES
from app.ingest.parser import parse_amount, parse_date, parse_file


def cfg(key):
    return next(p for p in PROFILES if p["key"] == key)["config"]


def test_amounts():
    assert parse_amount("1,40,000.50") == Decimal("140000.50")
    assert parse_amount("₹ 2,000 Cr") == Decimal("2000.00")
    assert parse_amount("(500)") == Decimal("-500.00")
    assert parse_amount("") is None and parse_amount("abc") is None


def test_dates():
    assert parse_date("02-Apr-26") == date(2026, 4, 2)
    assert parse_date("19/10/2026") == date(2026, 10, 19)
    assert parse_date("01-Oct-26, 02-Oct-26") == date(2026, 10, 1)
    assert parse_date(46300) == date(2026, 10, 5)


def test_wide_billing_layout_with_title_rows(tmp_path):
    f = tmp_path / "billing.csv"
    f.write_text(
        "Horizon Daily Billing,,,,\n,,,,\n"
        "Date,Invoice No,Customer Name,UPI,Card,Cash\n"
        "01-10-2026,INV-1,Mr. A,1000,500,200\n"
        "01-10-2026,INV-2,Ms. B,,2500,\n"
        "Total,,,1000,3000,200\n"
    )
    rows = parse_file(f, cfg("billing_sheet_modes"))  # only some of the known mode columns are present
    assert [(r.reference, r.mode, r.amount) for r in rows] == [
        ("INV-1", "UPI", Decimal("1000.00")),
        ("INV-1", "Card", Decimal("500.00")),
        ("INV-1", "Cash", Decimal("200.00")),
        ("INV-2", "Card", Decimal("2500.00")),
    ]


def test_zoho_open_invoices_with_payment_reference(tmp_path):
    f = tmp_path / "zoho.csv"
    f.write_text(
        "Invoice Date,Invoice Number,Customer Name,Total,Balance,Invoice Status,Reference#\n"
        "2026-10-01,INV-1,A,1000,1000,Sent,432198765012\n"
        "2026-10-01,INV-2,B,2500,500,Partially Paid,601260\n"
        "2026-10-01,INV-3,C,700,0,Paid,111\n"
    )
    rows = parse_file(f, cfg("zoho_open_invoices"))
    assert [(r.reference, r.amount, r.payment_ref, r.mode) for r in rows] == [
        ("INV-1", Decimal("1000.00"), "432198765012", "UPI"),
        ("INV-2", Decimal("500.00"), "601260", "Card"),  # balance due, card digits
    ]


def test_statement_alternative_headers_and_exclude(tmp_path):
    f = tmp_path / "paytm.csv"
    f.write_text("Settled Date,Payer Name,Amount\n02-Oct-26,RAVI K,1000\n02-Oct-26,EDI Rental Charges,-118\n")
    rows = parse_file(f, cfg("payment_statement"))
    assert len(rows) == 1 and rows[0].counterparty == "RAVI K" and rows[0].date == date(2026, 10, 2)
