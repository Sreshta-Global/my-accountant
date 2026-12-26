"""B2B amendments in GSTR-2A/2B: reading B2BA / CDNRA and taking revised less original in the month of the amendment."""

import openpyxl
from sqlalchemy import delete, select

from app.audit import itc_review as ir
from app.audit.returns import read_return
from app.core.db import engine, session_factory, set_tenant
from app.models import GstApproval, ItcLine, Org, ReturnFile, ReturnReco, User

SUP = "29AEUPR0171F3Z2"
OWN = "29AAACN1234N1Z5"
B2B_HEAD = [["GSTIN of supplier", "Trade/Legal name", "Invoice Details", "", "", "", "Place of supply", "Supply Attract Reverse Charge",
             "Taxable Value (₹)", "Tax Amount", "", "", "", "GSTR-1/IFF/GSTR-5 Period", "GSTR-1/IFF/GSTR-5 Filing Date", "ITC Availability",
             "Reason", "Applicable % of Tax Rate"],
            ["", "", "Invoice number", "Invoice type", "Invoice Date", "Invoice Value(₹)", "", "", "", "Integrated Tax(₹)", "Central Tax(₹)",
             "State/UT Tax(₹)", "Cess(₹)", "", "", "", "", ""]]


def _book(path, period_text, b2b_rows, b2ba_rows=(), cdnra_rows=()):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Read me"
    ws.append(["Goods and Services Tax - GSTR-2B"])
    ws.append(["Tax period", period_text])
    ws.append(["GSTIN", OWN])
    b = wb.create_sheet("B2B")
    b.append(["Taxable inward supplies received from registered persons"])
    for r in B2B_HEAD + list(b2b_rows):
        b.append(r)
    if b2ba_rows:
        a = wb.create_sheet("B2BA")
        a.append(["Amendments to previously filed invoices by supplier"])
        a.append(["Original Details", "", "Revised Details"])
        a.append(["Invoice number", "Invoice Date"] + B2B_HEAD[0])
        a.append(["", ""] + B2B_HEAD[1])
        for r in b2ba_rows:
            a.append(r)
    if cdnra_rows:
        c = wb.create_sheet("B2B-CDNRA")
        c.append(["Amendments to previously filed Credit/Debit notes by supplier"])
        c.append(["Original Details", "", "", "Revised Details"])
        c.append(["Note type", "Note Number", "Note date", "GSTIN of supplier", "Trade/Legal name", "Credit note/Debit note details", "", "",
                  "", "", "Place of supply", "Supply Attract Reverse Charge", "Taxable Value (₹)", "Tax Amount", "", "", "",
                  "GSTR-1/IFF/GSTR-5 Period", "GSTR-1/IFF/GSTR-5 Filing Date", "ITC Availability", "Reason"])
        c.append(["", "", "", "", "", "Note type", "Note Number", "Note Supply type", "Note date", "Note Value (₹)", "", "", "",
                  "Integrated Tax(₹)", "Central Tax(₹)", "State/UT Tax(₹)", "Cess(₹)", "", "", "", ""])
        for r in cdnra_rows:
            c.append(r)
    wb.save(path)
    return path


def _inv(no, d, taxable, cgst, gstin=SUP, avail="Yes"):
    return [gstin, "Dattatreya Enterprises", no, "Regular", d, taxable + 2 * cgst, "29-Karnataka", "No", taxable, 0, cgst, cgst, 0,
            "Dec'25", "11/01/2026", avail, "", ""]


def test_read_b2ba_and_cdnra(tmp_path):
    p = _book(tmp_path / "022026_29AAACN1234N1Z5_GSTR2B_16032026.xlsx", "February 2026",
              [_inv("F-1", "05/02/2026", 1000, 90)],
              [["517-2025-26", "22/12/2025"] + _inv("517A-2025-26", "31/12/2025", 544766, 49028.94)],
              [["Credit Note", "CN-7", "10/12/2025", SUP, "Dattatreya Enterprises", "Credit Note", "CN-7A", "Regular", "12/12/2025", 1180,
                "29-Karnataka", "No", 1000, 0, 90, 90, 0, "Dec'25", "11/01/2026", "Yes", ""]])
    r = read_return(p)
    assert (r["kind"], r["period"]) == ("GSTR2B", "2026-02")
    assert r["tables"]["b2b"]["cgst"] == 90  # the amendment is not in the month's own B2B
    assert r["tables"]["amend_b2b"]["cgst"] == 49028.94
    a = next(d for d in r["docs"] if d["section"] == "b2b amend")
    assert (a["no"], a["date"], a["orig_no"], a["orig_date"], a["orig_section"]) == \
        ("517A-2025-26", "2025-12-31", "517-2025-26", "2025-12-22", "b2b")
    n = next(d for d in r["docs"] if d["section"] == "credit note amend")
    assert (n["no"], n["orig_no"], n["orig_section"], n["cgst"]) == ("CN-7A", "CN-7", "credit note", 90)


def _doc(section, no, d, cgst, **kw):
    return {"section": section, "gstin": SUP, "party": "Dattatreya Enterprises", "no": no, "date": d, "taxable": round(cgst * 100 / 9, 2),
            "igst": 0.0, "cgst": cgst, "sgst": cgst, "cess": 0.0, "rcm": False, "itc": True, **kw}


def test_run_takes_revised_less_original():
    """Neuron, Feb-26: 517-2025-26 (Jan 2B, CGST/SGST 52,220.70) amended to 517A-2025-26 (49,028.94): Feb 2B ITC falls by 3,191.76 a head."""
    from app.audit import recon

    engine()
    db = session_factory()()
    set_tenant(db, None, True)
    org = db.scalar(select(Org).where(Org.name.like("Horizon%")))
    db.execute(delete(GstApproval).where(GstApproval.org_id == org.id))
    db.execute(delete(ItcLine).where(ItcLine.org_id == org.id))
    db.execute(delete(ReturnFile).where(ReturnFile.org_id == org.id))
    uid = db.scalar(select(User.id).where(User.email == "admin@sreshta.local"))

    def rf(period, tables, docs):
        return ReturnFile(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, kind="GSTR2B", period=period, fy="2025-26",
                          source="excel", filename=f"{period}.xlsx", data={"tables": tables, "docs": docs}, uploaded_by=uid)

    jan = rf("2026-01", {"b2b": {"taxable": 580230, "igst": 0, "cgst": 52220.70, "sgst": 52220.70, "cess": 0}},
             [_doc("b2b", "517-2025-26", "2025-12-22", 52220.70)])
    feb = rf("2026-02", {"b2b": {"taxable": 1000, "igst": 0, "cgst": 90, "sgst": 90, "cess": 0},
                         "amend_b2b": {"taxable": 544766, "igst": 0, "cgst": 49028.94, "sgst": 49028.94, "cess": 0}},
             [_doc("b2b", "F-1", "2026-02-05", 90),
              _doc("b2b amend", "517A-2025-26", "2025-12-31", 49028.94, orig_no="517-2025-26", orig_date="2025-12-22", orig_section="b2b"),
              _doc("b2b amend", "OLD-9A", "2025-03-30", 900, orig_no="OLD-9", orig_date="2025-03-28", orig_section="b2b")])
    net2b = round(90 + 900 + 49028.94 - 52220.70, 2)
    h = lambda v: {"taxable": 0, "igst": 0, "cgst": v, "sgst": v, "cess": 0}  # noqa: E731
    b3 = ReturnFile(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, kind="GSTR3B", period="2026-02", fy="2025-26",
                    source="json", filename="3b.json", data={"tables": {"4A5": h(net2b + 52221), "4D1": h(52221)}, "docs": []},
                    uploaded_by=uid)
    db.add(b3)
    rec = ReturnReco(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, fy="2025-26", status="running", created_by=uid,
                     stats={"source": "upload"})
    db.add_all([jan, feb, rec])
    db.flush()
    recon.run(db, rec, lambda *a: None)
    tabs = {t["code"]: t for t in rec.result["tables"]}
    row = next(r for r in tabs["itc_2a"]["rows"] if r["period"] == "2026-02")
    cg = [m["key"] for m in tabs["itc_2a"]["measures"]].index("cgst")
    # own B2B 90 + OLD-9A taken in full (original not on file) 900 + (49,028.94 - 52,220.70)
    assert row["cells"][cg][1] == round(90 + 900 + 49028.94 - 52220.70, 2)
    assert "includes 2 amendments" in row["note"]
    assert row["cells"][cg] == [net2b, net2b, 0]  # 3B 4A(5) less 4D(1), the reclaim of ITC reversed earlier
    parts = next(r for r in tabs["itc_2a_parts"]["rows"] if r["period"] == "2026-02")
    keys = [m["key"] for m in tabs["itc_2a_parts"]["measures"]]
    assert parts["cells"][keys.index("am")][0] == round(2 * (900 + 49028.94 - 52220.70), 2)
    assert parts["cells"][keys.index("b3_4d1")][0] == -104442 and parts["cells"][keys.index("diff")][0] == 0
    det = next(d for d in rec.result["details"] if d["code"] == "amendments")
    by = {r["no"]: r for r in det["rows"]}
    assert by["517A-2025-26"]["orig_in"] == recon.label("2026-01")
    assert by["517A-2025-26"]["change"] == round(2 * (49028.94 - 52220.70), 2)
    assert "not in any uploaded" in by["OLD-9A"]["note"] and "FY 2024-25" in by["OLD-9A"]["note"]
    # annual line 1: the original is taken back and the revised taken, both dated in the year
    ann = rec.result["annual"]["computed"]
    assert ann["1"]["cgst"] == round(52220.70 + 90 - 52220.70 + 49028.94, 2)
    assert ann["2"]["cgst"] == 900  # OLD-9A is dated in the previous year
    # ITC review: the revised invoice takes the original's place
    keys = {ln.doc_no for ln in db.scalars(select(ItcLine).where(ItcLine.org_id == org.id, ItcLine.fy == "2025-26"))}
    assert "517A-2025-26" in keys and "517-2025-26" not in keys
    db.rollback()
    db.close()


def test_review_matches_revised_to_books_by_original_number():
    two = [{"key": f"{SUP}|I|{ir.norm_no('517A-2025-26')}", "gstin": SUP, "party": "", "no": "517A-2025-26", "norm": ir.norm_no("517A-2025-26"),
            "date": "2025-12-31", "doc_type": "invoice", "kind": "GSTR2B", "period": "2026-02", "late": False, "taxable": 544766,
            "igst": 0.0, "cgst": 49028.94, "sgst": 49028.94, "cess": 0.0, "amends": "517-2025-26", "alt_norm": ir.norm_no("517-2025-26")}]
    books = [{"key": f"{SUP}|I|{ir.norm_no('517-2025-26')}", "gstin": SUP, "party": "", "no": "517-2025-26", "norm": ir.norm_no("517-2025-26"),
              "date": "2025-12-22", "doc_type": "invoice", "kind": "bill", "id": 1, "taxable": 580230, "igst": 0.0, "cgst": 52220.70,
              "sgst": 52220.70, "cess": 0.0}]
    (row,) = ir.match(two, books)
    assert row["two"] and row["books"]  # paired, so the review shows "Amount differs", not two unmatched lines


def test_3b_payment_table_and_2b_imports(tmp_path):
    from app.audit import returns as rt

    text = "\n".join([
        "4. Eligible ITC", "(A) ITC Available (whether in full or part)", "(5) All other ITC 100.00 200.00 200.00 0.00",
        "6.1 Payment of tax",
        "Description Total tax payable Adjustment of negative liability Net Tax Payable Tax paid through ITC Tax paid in cash Interest paid in cash Late fee paid in cash",
        "Integrated tax Central tax State/UT tax Cess",
        "(A) Other than reverse charge",
        "Integrated tax 1,000.00 0.00 1,000.00 600.00 100.00 100.00 0.00 200.00 0.00 -",
        "Central tax 500.00 0.00 500.00 50.00 300.00 - - 150.00 10.00 25.00",
        "State/UT tax 500.00 0.00 500.00 50.00 - 300.00 - 150.00 10.00 25.00",
        "Cess 0.00 0.00 0.00 - - - 0.00 0.00 0.00 -",
        "(B) Reverse charge",
        "Central tax 90.00 0.00 90.00 - - - - 90.00 - -",
    ])
    t = rt._3b_pdf(text)
    assert t["4A5"]["cgst"] == 200
    assert t["6.1_itc"]["igst"] == 800 and t["6.1_itc"]["cgst"] == 350 and t["6.1_cash"]["cgst"] == 240
    assert t["6.1_fee"]["cgst"] == 25 and t["6.1_interest"]["sgst"] == 10
    j = rt._3b_json({"gstin": OWN, "ret_period": "022026", "tx_pmt": {
        "pdcash": [{"ipd": 200, "cpd": 150, "spd": 150, "c_lfeepd": 25, "s_lfeepd": 25}],
        "pditc": {"i_pdi": 600, "i_pdc": 100, "i_pds": 100, "c_pdi": 50, "c_pdc": 300, "s_pdi": 50, "s_pds": 300}}})
    assert j["tables"]["6.1_itc"] == {"taxable": 0, "igst": 800, "cgst": 350, "sgst": 350, "cess": 0}
    assert j["tables"]["6.1_fee"]["sgst"] == 25 and j["tables"]["6.1_cash"]["igst"] == 200

    p = _book(tmp_path / "022026_29AAACN1234N1Z5_GSTR2B.xlsx", "February 2026", [_inv("F-1", "05/02/2026", 1000, 90)])
    wb = openpyxl.load_workbook(p)
    ws = wb.create_sheet("IMPG")
    ws.append(["Import of goods from overseas on bill of entry"])
    ws.append(["Icegate Reference Date", "Port Code", "Bill of Entry Details", "", "", "Amount of tax (₹)", "", "Amended (Yes)"])
    ws.append(["", "", "Number", "Date", "Taxable Value", "Integrated Tax(₹)", "Cess(₹)", ""])
    ws.append(["01/02/2026", "INBLR4", "1234567", "30/01/2026", 10000, 1800, 0, ""])
    wb.save(p)
    got = read_return(p)
    assert "impg" in got["tables"], (got["tables"].keys(), openpyxl.load_workbook(p).sheetnames)
    assert got["tables"]["impg"]["igst"] == 1800


def test_gstr1_amendments_reach_gstr9_tables():
    from app.audit import gstr9
    from app.audit.returns import _r1_json

    engine()
    db = session_factory()()
    set_tenant(db, None, True)
    org = db.scalar(select(Org).where(Org.name.like("Horizon%")))
    db.execute(delete(ReturnFile).where(ReturnFile.org_id == org.id))
    uid = db.scalar(select(User.id).where(User.email == "admin@sreshta.local"))
    item = lambda tx, c: [{"num": 1, "itm_det": {"txval": tx, "camt": c, "samt": c}}]  # noqa: E731
    jun = _r1_json({"gstin": OWN, "fp": "062024", "b2b": [{"ctin": SUP, "inv": [{"inum": "S-1", "idt": "05-06-2024", "itms": item(1000, 90)},
                                                                                  {"inum": "S-2", "idt": "06-06-2024", "itms": item(500, 45)}]}]})
    aug = _r1_json({"gstin": OWN, "fp": "082024", "b2ba": [{"ctin": SUP, "inv": [
        {"oinum": "S-1", "oidt": "05-06-2024", "inum": "S-1A", "idt": "05-06-2024", "itms": item(1200, 108)}]}]})
    may = _r1_json({"gstin": OWN, "fp": "052025", "b2ba": [{"ctin": SUP, "inv": [
        {"oinum": "S-2", "oidt": "06-06-2024", "inum": "S-2A", "idt": "06-06-2024", "itms": item(400, 36)}]}]})

    def rf(r):
        return ReturnFile(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, kind="GSTR1", period=r["period"], fy="",
                          source="json", filename=r["period"] + ".json", data={"tables": r["tables"], "docs": r["docs"]}, uploaded_by=uid)

    db.add_all([rf(jun), rf(aug), rf(may)])
    db.flush()
    s = gstr9.Sources(db, org.id, "2024-25")
    got = {k: v for k, (v, _) in gstr9._r1_amends(s).items()}
    assert got["4K"]["taxable"] == 200 and got["4K"]["cgst"] == 18 and got["4L"]["taxable"] == 0
    assert got["11"]["taxable"] == 100 and got["11"]["cgst"] == 9  # next May's amendment reduced a June-24 invoice
    db.rollback()
    db.close()
