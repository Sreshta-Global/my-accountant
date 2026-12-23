"""IGST paid at customs booked as a bill line on the Input IGST ledger (Influx: vendor "Indian Customs EDI System")."""
from app.audit import recon
from app.audit.registers import itc_head


def _ln(account, taxable, tax=0.0, **kw):
    return {"name": account, "hsn": "", "account": account, "taxable": taxable, "tax": tax, "itc": None,
            "rcm": False, "rcm_tax": 0.0, "type": "", **kw}


def _bill(party, lines, treatment="business_none", gstin="", date="2026-02-10", kind="bill"):
    return {"date": date, "kind": kind, "party": party, "party_id": "1", "treatment": treatment, "currency": "INR",
            "gstin": gstin, "lines": lines, "place": "", "number": "BE1"}


def test_customs_bill_input_igst_is_4a1():
    bills = [_bill("Indian Customs EDI System", [_ln("Custom Duty Charges", 12000.0), _ln("Input IGST", 6155.59)]),
             # a duty bill from a clearing agent: no customs in the name, but a Custom Duty line
             _bill("ABC Clearing", [_ln("Custom Duty", 500.0), _ln("Input IGST", 100.0)], date="2026-02-20")]
    out = recon.itc_books(bills, {}, "29AAAAA0000A1Z5", itc_head)
    assert out["2026-02"]["4A1"]["igst"] == 6255.59
    assert out["2026-02"]["4A5"]["igst"] == 0
    # without a ledger rule the lines stay plain expense, as before
    assert recon.itc_books(bills, {}, None)["2026-02"]["4A1"]["igst"] == 0


def test_input_ledger_line_on_ordinary_bill_is_4a5_and_taxed_lines_untouched():
    b = _bill("Local Co", [_ln("Input CGST", 90.0), _ln("Rent", 1000.0, tax=180.0)], treatment="business_gst", gstin="29BBBBB1111B1Z5")
    out = recon.itc_books([b], {}, "29AAAAA0000A1Z5", itc_head)
    assert out["2026-02"]["4A5"]["cgst"] == 90.0 + 90.0
    assert recon.customs_doc(b) is False


def test_gstr1_hsn_json_and_excel(tmp_path):
    import json

    import openpyxl

    from app.audit.returns import hsn_merge, read_return

    data = {"gstin": "29AAAAA0000A1Z5", "fp": "062023", "b2cs": [{"sply_ty": "INTRA", "rt": 18, "typ": "OE", "pos": "29", "txval": 100,
                                                                 "camt": 9, "samt": 9}],
            "hsn": {"hsn_b2b": [{"num": 1, "hsn_sc": "998314", "desc": "IT", "uqc": "NA", "qty": 0, "rt": 18, "txval": 1000, "camt": 90, "samt": 90}],
                    "hsn_b2c": [{"num": 1, "hsn_sc": "998314", "uqc": "NA", "qty": 0, "rt": 18, "txval": 100, "camt": 9, "samt": 9}]}}
    p = tmp_path / "r1.json"
    p.write_text(json.dumps(data))
    r = read_return(p, "r1.json")
    assert len(r["hsn"]) == 2 and hsn_merge(r["hsn"])[0]["taxable"] == 1100

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "b2cs"
    ws.append(["Summary For B2CS(7)"])
    ws.append(["Type", "Place Of Supply", "Rate", "Applicable % of Tax Rate", "Taxable Value", "Cess Amount", "E-Commerce GSTIN"])
    ws.append(["OE", "29-Karnataka", 18, "", 100, 0, ""])
    h = wb.create_sheet("hsn(b2c)")
    h.append(["Summary For HSN(12)"])
    h.append(["HSN", "Description", "UQC", "Total Quantity", "Total Value", "Rate", "Taxable Value", "Integrated Tax Amount",
              "Central Tax Amount", "State/UT Tax Amount", "Cess Amount"])
    h.append([8471.0, "Laptop", "NOS-NUMBERS", 2, 236, 18, 200, 0, 18, 18, 0])
    p2 = tmp_path / "GSTR1_062023.xlsx"
    wb.save(p2)
    r = read_return(p2, p2.name)
    assert r["hsn"][0]["hsn"] == "8471" and r["hsn"][0]["uqc"] == "NOS" and r["hsn"][0]["rate"] == 18 and r["hsn"][0]["taxable"] == 200
