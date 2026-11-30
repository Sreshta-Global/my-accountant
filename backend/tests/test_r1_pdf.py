"""GSTR-1 / GSTR-1A portal PDF layouts (text as pypdf extracts it; amounts made up)."""

from app.audit.returns import _r1_pdf

HEAD = "Description No. of records Document Type Value (₹) Integrated Tax (₹) Central Tax (₹) State/UT Tax (₹) Cess (₹)"
BREAK = ["IP Address: 1.2.3.4", "  FINAL  ", HEAD]

PLAIN = "\n".join([
    "FORM GSTR-1", "[See rule 59(1)]", "Details of outward supplies of goods or services", "Financial year 2025-26", "Tax period June",
    "1 GSTIN 29AAAAA0000A1Z5", HEAD,
    "4A - Taxable outward supplies made to registered persons (other than reverse charge supplies) including supplies - B2B Regular",
    "Total 17 Invoice 6,20,474.00 4,950.00 53,367.66 53,367.66 0.00", " ",
    "4B - Taxable outward supplies made to registered persons attracting tax on reverse charge - B2B Reverse charge",
    "Total 0 Invoice 0.00 0.00 0.00 0.00 0.00", " ",
    "5 - Taxable outward inter-state supplies made to unregistered persons (where invoice value is more than Rs. 2.5 lakh) - B2CL (Large)",
    "Total 1 Invoice 3,00,000.00 54,000.00 0.00", " ",
    "6A – Exports (with/without payment)", "Total 0 Invoice 0.00 0.00 0.00", "-  EXPWP 0 Invoice 0.00 0.00 0.00", "-  EXPWOP 0 Invoice 0.00",
    "7- Taxable supplies (Net of debit and credit notes) to unregistered persons - B2CS (Others)",
    *BREAK,
    "Total 1 Net Value 15,000.00 2,700.00 0.00 0.00 0.00", " ",
    "8 - Nil rated, exempted and non GST outward supplies", "Total 700.00", "-  Nil 500.00", "-  Exempted 200.00", "-  Non-GST 0.00", " ",
    "9A - Amendment to taxable outward supplies made to registered person in returns of earlier tax periods in table 4 - B2B Regular",
    "Amended amount - Total 1 Invoice 9,999.00 0.00 0.00 0.00 0.00",
    "Net differential amount (Amended - Original) 999.00 0.00 0.00 0.00 0.00",
    "9B - Credit/Debit Notes (Registered) – CDNR", *BREAK,
    "Total - Net off debit/credit notes (Debit notes - Credit notes) 1 Note -500.00 0.00 -45.00 -45.00 0.00",
    "Credit / Debit notes issued to registered person for taxable outward supplies in table 4 other than table 6 - B2B Regular",
    "Net Total (Debit notes – Credit notes) 1 Note -500.00 0.00 -45.00 -45.00 0.00",
    "9B - Credit/Debit Notes (Unregistered) – CDNUR",
    "Total - Net off debit/credit notes (Debit notes - Credit notes) 1 Note -1,000.00 0.00 0.00", "Unregistered Type ",
    "-  B2CL 0 Note 0.00 0.00 0.00", "-  EXPWP 0 Note 0.00 0.00 0.00", "-  EXPWOP 1 Note -1,000.00",
    "12 - HSN-wise summary of outward supplies", "Total 7 NA 6,35,474.00 7,650.00 53,367.66 53,367.66 0.00",
    "Total Liability (Outward supplies other than Reverse charge) 9,34,674.00 61,650.00 53,322.66 53,322.66 0.00",
])

CONSOLIDATED = "\n".join([
    "FILED Consolidated Summary of FORM GSTR-1 and GSTR-1A", "Financial year 2025-26", "Tax period May", HEAD,
    "4A - Taxable outward supplies made to registered persons (other than reverse charge supplies)- B2B Regular",
    "GSTR-1 10 Invoice 3,35,474.00 4,500.00 27,942.66 27,942.66 0.00",
    "GSTR-1A 0 Invoice 0.00 0.00 0.00 0.00 0.00",
    "Total (GSTR-1+GSTR-1A) 10 Invoice 3,35,474.00 4,500.00 27,942.66 27,942.66 0.00", " ",
    "6A – Exports (with/without payment)", "Total - GSTR-1 0 Invoice 0.00 0.00 0.00", "-  EXPWP 0 Invoice 0.00 0.00 0.00",
    "Total - GSTR-1A 0 Invoice 0.00 0.00 0.00", "Total (GSTR-1+GSTR-1A) 0 Invoice 0.00 0.00 0.00", "-  EXPWP 0 Invoice 0.00 0.00 0.00",
    "IP Address: 1.2.3.4", "  FILED  ", HEAD, "-  EXPWOP 0 Invoice 0.00",
    "7- Taxable supplies (Net of debit and credit notes) to unregistered persons - B2CS (Others)",
    "Total - GSTR-1 0 Net Value 0.00 0.00 0.00 0.00 0.00",
    "Total - GSTR-1A 1 Net Value 1,20,000.00 21,600.00 0.00 0.00 0.00",
    "Total (GSTR-1+GSTR-1A) 1 Net Value 1,20,000.00 21,600.00 0.00 0.00 0.00", " ",
    "8 - Nil rated, exempted and non GST outward supplies",
    "Total - GSTR-1 0.00", "-  Nil 0.00", "-  Exempted 0.00", "-  Non-GST 0.00",
    "Total - GSTR-1A 50.00", "-  Nil 50.00", "-  Exempted 0.00", "-  Non-GST 0.00",
    "Total (GSTR-1+GSTR-1A) 50.00", "-  Nil 50.00", "-  Exempted 0.00", "-  Non-GST 0.00",
    "9A - Amendment to taxable outward supplies - B2B Regular",
    "Total Amended amount (GSTR-1+GSTR-1A) 0 Invoice 5.00 0.00 0.00 0.00 0.00",
    "Total Net differential amount (Amended - Original) ", "(GSTR-1+GSTR-1A)", "5.00 0.00 0.00 0.00 0.00",
    "9B - Credit/Debit Notes (Registered) – CDNR",
    "Net off debit/credit notes (Debit notes - Credit notes) – ", "GSTR-1", "1 Note -100.00 0.00 -9.00 -9.00 0.00",
    "Net Total (Debit notes – Credit notes) 1 Note -100.00 0.00 -9.00 -9.00 0.00",
    "Total Net off debit/credit notes (Debit notes - Credit notes)  ", "(GSTR-1 + GSTR-1A)", "1 Note -100.00 0.00 -9.00 -9.00 0.00",
    "Total Liability (Outward supplies other than Reverse charge) - (GSTR-1 and GSTR-1A) 4,55,374.00 26,100.00 27,933.66 27,933.66 0.00",
    "Total - GSTR-1 3,35,474.00 4,500.00 27,942.66 27,942.66 0.00",
])

ONLY_1A = "\n".join([
    "FILED FORM GSTR-1A", "[See rule 59(1)]", "Amendment of outward supplies of goods or services for current tax period",
    "Financial year 2025-26", "Tax period May", HEAD,
    "4A - Taxable outward supplies made to registered persons (other than reverse charge supplies) - B2B Regular",
    "Total 0 Invoice 0.00 0.00 0.00 0.00 0.00",
    "7- Taxable supplies (Net of debit and credit notes) to unregistered persons - B2CS (Others)",
    "IP Address: 1.2.3.4", "  FILED  ", HEAD,
    "Total 1 Net Value 1,20,000.00 21,600.00 0.00 0.00 0.00",
    "Total Liability (Outward supplies other than Reverse charge) 1,20,000.00 21,600.00 0.00 0.00 0.00",
])


def h(row):
    return [row["taxable"], row["igst"], row["cgst"], row["sgst"], row["cess"]]


def test_plain_gstr1_pdf():
    t, warn = _r1_pdf(PLAIN)
    assert h(t["b2b"]) == [620474.0, 4950.0, 53367.66, 53367.66, 0.0]
    assert h(t["b2cs"]) == [15000.0, 2700.0, 0.0, 0.0, 0.0]  # after the page break
    assert h(t["b2cl"]) == [300000.0, 54000.0, 0.0, 0.0, 0.0]
    assert t["nil"]["taxable"] == 500.0 and t["exempt"]["taxable"] == 200.0
    assert h(t["notes"]) == [-1500.0, 0.0, -45.0, -45.0, 0.0]  # 9B registered and unregistered, totals only, not their breakdown
    assert t["b2b"]["taxable"] != 9999.0 and warn == []


def test_consolidated_gstr1_and_1a_pdf():
    t, warn = _r1_pdf(CONSOLIDATED)
    assert h(t["b2b"]) == [335474.0, 4500.0, 27942.66, 27942.66, 0.0]
    assert h(t["b2cs"]) == [120000.0, 21600.0, 0.0, 0.0, 0.0]
    assert t["nil"]["taxable"] == 50.0
    assert h(t["notes"]) == [-100.0, 0.0, -9.0, -9.0, 0.0]
    assert warn == []


def test_gstr1a_pdf():
    t, warn = _r1_pdf(ONLY_1A)
    assert h(t["b2cs"]) == [120000.0, 21600.0, 0.0, 0.0, 0.0] and t["b2b"]["taxable"] == 0 and warn == []


def test_liability_mismatch_warns():
    _, warn = _r1_pdf(ONLY_1A.replace("Total 1 Net Value 1,20,000.00", "Total 1 Net Value 1,10,000.00"))
    assert warn


def test_3b_pdf_rows_with_dashes():
    from app.audit.returns import _3b_pdf

    t = _3b_pdf("\n".join([
        "3.1 Details of Outward supplies and inward supplies liable to reverse charge",
        "Nature of Supplies Total Taxable value Integrated Tax Central Tax State/UT Tax Cess",
        "(a) Outward taxable supplies (other than zero rated, nil rated and", "exempted)",
        "372074.00 4500.00 31236.66 31236.66 0.00",
        "(b) Outward taxable supplies (zero rated) 1175368.04 0.00 - - 0.00",
        "(c ) Other outward supplies (nil rated, exempted) 25.00 - - - -",
        "(d) Inward supplies (liable to reverse charge) 7500.00 1350.00 0.00 0.00 0.00",
        "(e) Non-GST outward supplies 0.00 - - - -",
    ]))
    assert h(t["3.1a"]) == [372074.0, 4500.0, 31236.66, 31236.66, 0.0]
    assert h(t["3.1b"]) == [1175368.04, 0.0, 0.0, 0.0, 0.0]
    assert t["3.1c"]["taxable"] == 25.0
    assert h(t["3.1d"]) == [7500.0, 1350.0, 0.0, 0.0, 0.0]
