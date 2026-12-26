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


def test_zoho_banking_multiline_export(tmp_path):
    """Zoho Banking export: one transaction over several rows inside 'Statement Details'."""
    import datetime as _dt

    import openpyxl

    from app.ingest.builtins import PROFILES

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Date", "Statement Details", "Deposits", "Withdrawals"])
    ws.append([_dt.datetime(2026, 9, 3), "Reference#:\xa0xxxxxxxx3692", 11800, None])
    ws.append([None, "Description:\xa0UPI-SOME BUYER-XXXX9028@YBL-HDFCXXXXXXX-PAYMENT Ref Num: XXXX3692", None, None])
    ws.append([_dt.datetime(2026, 9, 1), "Reference#:\xa0HDFCH01228293841", None, 64150])
    ws.append([None, "Description:\xa0NEFT DR-AUBLXXXX684-A VENDOR LLP-NETBANK MUM-HDFCHXXXX841-INVOICE 7 Ref Num: HDFCHXXXX3841", None, None])
    ws.append([None, "Payee:\xa0Counter-", None, None])
    p = tmp_path / "zoho_bank.xlsx"
    wb.save(p)
    cfg = next(x for x in PROFILES if x["key"] == "zoho_bank_transactions")["config"]
    rows = parse_file(p, cfg)
    assert [(r.date.isoformat(), r.amount, r.reference) for r in rows] == [
        ("2026-09-03", Decimal("11800.00"), "xxxxxxxx3692"), ("2026-09-01", Decimal("-64150.00"), "HDFCH01228293841")]
    assert rows[0].description == "UPI-SOME BUYER-XXXX9028@YBL-HDFCXXXXXXX-PAYMENT"  # "Ref Num" tail removed
    assert rows[1].raw["Payee"] == "Counter-"


def test_phonepe_settlement_headers_without_spaces(tmp_path):
    # PhonePe-style settlement export: CamelCase headers, no spaces ("SettlementDate" = "Settlement Date").
    import openpyxl
    from datetime import datetime

    f = tmp_path / "upi_settlement.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["PaymentType", "MerchantReferenceId", "PhonePeReferenceId", "From", "Instrument", "CreationDate",
               "TransactionDate", "SettlementDate", "BankReferenceNo", "Amount", "Fee", "IGST", "CGST", "SGST"])
    ws.append(["PAYMENT", "M-1", "T-001", "Gateway", "UPI_FULFILMENT", datetime(2026, 3, 31), datetime(2026, 3, 31),
               datetime(2026, 4, 1), "BANK-1", 3300, 0, 0, 0, 0])
    ws.append(["PAYMENT", "M-2", "T-002", "Gateway", "UPI_CC_FULFILMENT", datetime(2026, 4, 2), datetime(2026, 4, 2),
               datetime(2026, 4, 3), "BANK-2", 1250.5, 0, 0, 0, 0])
    ws.append([None] * 14)
    wb.save(f)
    rows = parse_file(f, cfg("payment_statement"))
    assert [(r.date, r.amount, r.reference, r.description) for r in rows] == [
        (date(2026, 4, 1), Decimal("3300.00"), "T-001", "BANK-1"),  # settlement date, not transaction date
        (date(2026, 4, 3), Decimal("1250.50"), "T-002", "BANK-2"),
    ]


def test_header_match_ignores_spaces_underscores_and_case(tmp_path):
    f = tmp_path / "s.csv"
    f.write_text("settled_date,AMOUNT RECEIVED,Transaction-ID\n01/04/2026,500,TX9\n")
    rows = parse_file(f, cfg("payment_statement"))
    assert [(r.date, r.amount, r.reference) for r in rows] == [(date(2026, 4, 1), Decimal("500.00"), "TX9")]


def test_billing_workbook_with_a_sheet_per_month(tmp_path):
    """Every visible sheet with the header is read; notes and hidden sheets are not. Column order differs by sheet."""
    import openpyxl
    from datetime import datetime

    f = tmp_path / "daily_billing.xlsx"
    wb = openpyxl.Workbook()
    apr = wb.active
    apr.title = "APR 2026"
    apr.append(["Date of Receipt", "Customer Name", "Invoice Number/ Sales Order No.", "Invoice Amount/ Sales Order Amount",
                "Cash", "UPI", "Card", "Total Received", "Date", "Amount"])
    apr.append(["13-04-26", "A", "INV-1", 1000, None, 1000, None, 1000, datetime(2026, 4, 30), 5000])  # Date = cash deposit
    apr.append(["14/04/2026", "B", "INV-2", 700, 200, None, 500, 700, None, None])
    may = wb.create_sheet("May 2026")
    may.append(["Invoice Details", None, "Amount Received"])  # a title row above the header
    may.append(["Date of Receipt", "Invoice Number/ Sales Order No.", "Customer Name", "Invoice Amount/ Sales Order Amount", "UPI"])
    may.append(["20-05-26", "INV-3", "C", 300, 300])
    hidden = wb.create_sheet("Sheet2")
    hidden.append(["Date of Receipt", "Invoice Number/ Sales Order No.", "UPI"])
    hidden.append(["21-05-26", "INV-X", 999])
    hidden.sheet_state = "hidden"
    wb.create_sheet("Notes").append(["Cash deposited on Fridays"])
    wb.save(f)
    rows = parse_file(f, cfg("billing_sheet_modes"))
    assert [(r.raw["Sheet"], r.date, r.reference, r.mode, r.amount) for r in rows] == [
        ("APR 2026", date(2026, 4, 13), "INV-1", "UPI", Decimal("1000.00")),  # the receipt date, not the deposit date
        ("APR 2026", date(2026, 4, 14), "INV-2", "Card", Decimal("500.00")),
        ("APR 2026", date(2026, 4, 14), "INV-2", "Cash", Decimal("200.00")),
        ("May 2026", date(2026, 5, 20), "INV-3", "UPI", Decimal("300.00")),
    ]


def test_day_first_dates_excel_read_month_first_are_swapped_back(tmp_path):
    """09/04/2026 typed on an mm/dd computer is stored as 4 Sep; 13/04/2026 stays text. The text dates show the
    sheet is April, so the 4 Sep cell is 9 Apr."""
    import openpyxl
    from datetime import datetime

    f = tmp_path / "april.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Date", "Invoice No", "UPI"])
    ws.append([datetime(2026, 9, 4), "INV-0", 100])  # really 9 Apr
    ws.append([datetime(2026, 4, 1), "INV-00", 100])  # already in April: left alone
    for d in range(13, 19):
        ws.append([f"{d}/04/2026", f"INV-{d}", 100])
    wb.save(f)
    rows = parse_file(f, cfg("billing_sheet_modes"))
    assert rows[0].date == date(2026, 4, 9) and rows[1].date == date(2026, 4, 1) and rows[2].date == date(2026, 4, 13)


def test_named_sheet_is_the_only_one_read(tmp_path):
    import openpyxl

    f = tmp_path / "two.xlsx"
    wb = openpyxl.Workbook()
    wb.active.title = "A"
    wb.active.append(["Date", "Invoice No", "UPI"])
    wb.active.append(["01/04/2026", "INV-A", 10])
    b = wb.create_sheet("B")
    b.append(["Date", "Invoice No", "UPI"])
    b.append(["02/04/2026", "INV-B", 20])
    wb.save(f)
    assert [r.reference for r in parse_file(f, {**cfg("billing_sheet_modes"), "sheet": "B"})] == ["INV-B"]
    assert [r.reference for r in parse_file(f, cfg("billing_sheet_modes"))] == ["INV-A", "INV-B"]


def test_csv_with_doubled_quote_after_first_4kb(tmp_path):
    """Zoho CSV: an item name with an inch mark (14"") appears only after the
    first 4 KB, so csv.Sniffer guessed doublequote=False and split the row."""
    from app.ingest.parser import read_table
    head = "Bill Number,Item Name,Item Tax Amount\n"
    filler = "".join(f"B-{i},Plain item {i},10.00\n" for i in range(300))
    tricky = 'B-X,"Evans S1430 14"" Puresound Snare Wire, 30 Strands",9146.82\n'
    p = tmp_path / "Bill.csv"
    p.write_text(head + filler + tricky, encoding="utf-8")
    rows = read_table(p)
    assert len(filler) > 4096
    assert rows[-1] == ["B-X", 'Evans S1430 14" Puresound Snare Wire, 30 Strands', "9146.82"]
