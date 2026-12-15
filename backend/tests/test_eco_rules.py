"""Settings-driven marketplace rules (15-Dec-2026 list): small made-up report rows for each case."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace as NS

from app.sales import eco, eco_rules
from app.sales.eco_formats import preset
from app.sales.eco_read import Row

KA, TS = "29AAIFO6014C1ZG", "36AAIFO6014C1ZH"


def row(**v):
    kind = v.pop("kind", "invoice")
    vals = {k: (Decimal(str(x)) if k in ("taxable", "tax", "igst", "cgst", "sgst", "total", "rate", "qty", "tcs", "tds", "cess") else x)
            for k, x in v.items()}
    return Row(part=0, sheet="s", row_no=0, values=vals, doc_type=kind)


def test_gst_inclusive_price_keeps_the_report_total():
    docs, _ = eco.build_docs([row(doc_no="IN-1", doc_date="01-04-2026", state="KARNATAKA", taxable="847.46", tax="152.54",
                                  cgst="152.54", rate="18", total="1000.00", hsn="33059090")])
    d = docs[0]
    assert d.total == Decimal("1000.00")
    (taxable, gross, _), = d.parts.values()
    assert gross == Decimal("1000.00")  # the line goes in tax-inclusive at the report's amount


def test_inter_state_sale_is_igst():
    docs, _ = eco.build_docs([row(doc_no="IN-2", state="MAHARASHTRA", seller_gstin=KA, taxable="500", tax="90", igst="90",
                                  rate="18", total="590")])
    d = docs[0]
    assert d.state == "27" and d.seller_gstin[:2] == "29" and d.igst == Decimal("90")


def test_mixed_rate_order_keeps_one_line_per_rate():
    docs, _ = eco.build_docs([
        row(doc_no="IN-3", state="KARNATAKA", taxable="100", tax="18", cgst="18", rate="18", total="118", sku="A"),
        row(doc_no="IN-3", state="KARNATAKA", taxable="100", tax="5", cgst="5", rate="5", total="105", sku="B")])
    d = docs[0]
    assert set(d.lines) == {"18", "5"} and d.total == Decimal("223")
    assert sorted(k[0] for k in d.parts) == ["18", "5"]


def test_multi_row_cashback_repeating_the_document_total():
    """Flipkart's cash back report gives the credit note's total on every row: each row is taxable + tax."""
    docs, info = eco.build_docs([
        row(kind="credit_note", doc_no="CN-9", original_no="FAB-1", state="KARNATAKA", taxable="10", tax="1.8", cgst="1.8", rate="18", total="17.70"),
        row(kind="credit_note", doc_no="CN-9", original_no="FAB-1", state="KARNATAKA", taxable="5", tax="0.9", cgst="0.9", rate="18", total="17.70")])
    d = docs[0]
    assert d.total == Decimal("17.70") and info["repeated_total"] == 1
    assert sum(g for _, g, _ in d.parts.values()) == Decimal("17.70")
    # a report that gives each row its own amount is left alone
    docs, info = eco.build_docs([
        row(doc_no="IN-5", state="KARNATAKA", taxable="100", tax="18", cgst="18", rate="18", total="118"),
        row(doc_no="IN-5", state="KARNATAKA", taxable="100", tax="18", cgst="18", rate="18", total="118")])
    assert docs[0].total == Decimal("236") and "repeated_total" not in info


def test_unmapped_state_hsn_and_warehouse(monkeypatch):
    from app.models import SalesInvoice
    from app.sales import eco_service as es

    docs, _ = eco.build_docs([row(doc_no="IN-6", state="Keralam", taxable="100", tax="18", igst="18", rate="18", total="118")])
    assert docs[0].state is None and docs[0].state_raw == "Keralam"
    assert eco_rules.state_from({"states": {"Keralam": "KL"}}, "KERALAM") == "32"
    cfg = {"lock_date": None, "states": {}}
    monkeypatch.setattr(es, "settings", lambda db, oid: cfg)
    monkeypatch.setattr(es, "registrations", lambda db, oid: [KA, TS])
    inv = SalesInvoice(org_id=1, invoice_no="HYD8-1", invoice_date=date(2026, 4, 2), place_of_supply=None,
                       extracted={"state_raw": "Keralam", "warehouse": "HYD8", "seller_gstin": None, "hsn": ["3305"]})
    probs = es.rule_problems(None, inv)
    assert any("Keralam" in p for p in probs) and any("warehouse HYD8" in p for p in probs)
    cfg["hsn_map"] = {}
    assert "fewer than 6 digits" in es.hsn_problem(None, inv)
    cfg["lock_date"] = "2026-04-30"
    assert any("books-locked" in p for p in es.rule_problems(None, inv))


def test_second_gstin_fulfilment_centre():
    cfg = {"warehouses": [{"code": "HYD", "gstin": TS}, {"code": "HYD8X", "gstin": KA}, {"code": "BLR", "gstin": KA}]}
    assert eco_rules.warehouse_gstin(cfg, "HYD8", None) == TS
    assert eco_rules.warehouse_gstin(cfg, "HYD8X1", None) == KA  # the longest code wins
    assert eco_rules.warehouse_gstin(cfg, None, "BLR7-12") == KA  # from the invoice number when no warehouse column
    assert eco_rules.warehouse_gstin(cfg, "DEL4", "IN-1") is None


def _zoho(monkeypatch, zinv, cfg):
    from app.sales import eco_service as es
    from app.zoho import connection

    class Z:
        def get_all(self, path, key, **kw):
            return [r for r in zinv if kw["date_start"] <= r["date"] <= kw["date_end"]]

        def get(self, path, **kw):
            if path == "/invoices":
                return {"invoices": [r for r in zinv if r["invoice_number"] == kw["invoice_number"]]}
            if path.startswith("/invoices/"):
                return {"invoice": {"place_of_supply": "KA"}}
            return {"creditnotes": []}

    monkeypatch.setattr(connection, "client_for", lambda db, org: Z())
    monkeypatch.setattr(es, "settings", lambda db, oid: cfg)
    return es


def _inv(no, d, typ="invoice", orig=None, orders=None):
    from app.models import SalesInvoice

    return SalesInvoice(invoice_no=no, invoice_date=date.fromisoformat(d), total=Decimal("118"), doc_type=typ, ref_invoice_no=orig,
                        status="draft", customer_name="Amazon B2C", extracted={"seller_gstin": KA, "order_ids": orders or []},
                        warnings=[], org_id=1, place_of_supply="29")


def test_number_clash_gets_the_prefix_and_its_credit_note_follows(monkeypatch):
    zinv = [{"invoice_id": "9", "invoice_number": "IN-1", "date": "2025-04-03", "customer_name": "Amazon B2C", "total": 50, "balance": 0}]
    es = _zoho(monkeypatch, zinv, {"numbering": {"Amazon": {"prefix": "AMZ-", "suffix": "/26-27", "when": "clash"}}})
    inv, cn = _inv("IN-1", "2026-04-03"), _inv("C-1", "2026-04-09", "credit_note", "IN-1")
    b = NS(org_id=1, stats={}, id=0)
    es.zoho_check(NS(flush=lambda: None, scalars=lambda q: [], scalar=lambda q: None), b, [inv, cn], "Amazon")
    assert inv.invoice_no == "AMZ-IN-1/26-27" and inv.extracted["report_no"] == "IN-1" and inv.status == "draft"
    assert es.zoho_problems(inv) == [] and cn.ref_invoice_no == "AMZ-IN-1/26-27"
    assert b.stats["renumbered"] == 1 and b.stats["number_clash"] == 0


def test_return_of_an_earlier_months_renumbered_invoice(monkeypatch):
    es = _zoho(monkeypatch, [], {})
    earlier = _inv("AMZ-IN-7", "2026-04-20", orders=["403-7"])
    earlier.extracted["report_no"], earlier.batch_id = "IN-7", 5
    cn = _inv("C-7", "2026-05-04", "credit_note", "IN-7", orders=["403-7"])
    b = NS(org_id=1, stats={}, id=6)
    es.zoho_check(NS(flush=lambda: None, scalars=lambda q: [earlier], scalar=lambda q: None), b, [cn], "Amazon")
    assert cn.ref_invoice_no == "AMZ-IN-7"


def test_rerun_finds_the_prefixed_invoice_and_creates_no_duplicate(monkeypatch):
    zinv = [{"invoice_id": "9", "invoice_number": "IN-1", "date": "2025-04-03", "customer_name": "Amazon B2C", "total": 50, "balance": 0},
            {"invoice_id": "10", "invoice_number": "AMZ-IN-1", "date": "2026-04-03", "customer_name": "Amazon B2C", "total": 118, "balance": 118}]
    es = _zoho(monkeypatch, zinv, {"numbering": {"Amazon": {"prefix": "AMZ-", "when": "clash"}}})
    inv = _inv("IN-1", "2026-04-03")
    b = NS(org_id=1, stats={}, id=0)
    es.zoho_check(NS(flush=lambda: None, scalars=lambda q: [], scalar=lambda q: None), b, [inv], "Amazon")
    assert inv.status == "skipped" and inv.invoice_no == "AMZ-IN-1" and inv.extracted["in_zoho"]["invoice_id"] == "10"


def test_numbering_always_and_rates():
    cfg = {"numbering": {"Flipkart": {"prefix": "FK-", "when": "always"}}, "rates": {"Flipkart": {"tcs": 1}}}
    assert eco_rules.renamed(cfg, "Flipkart", "FAB123") == "FK-FAB123"
    assert eco_rules.renamed(cfg, "Flipkart", "FK-FAB123") == "FK-FAB123"
    assert eco_rules.renamed(cfg, "Amazon", "IN-1") is None
    assert eco_rules.rates(cfg, "Flipkart") == {"tds": 0.1, "tcs": 1.0}


def test_flipkart_layout_reads_warehouse_free():
    assert "warehouse" in preset("sales", "amazon_mtr")["parts"][0]["fields"]


def test_cashback_reversed_in_the_same_file_and_pending_and_not_invoiced():
    docs, info = eco.build_docs([
        row(doc_no="FAB-1", order_id="OD1", state="KARNATAKA", taxable="100", tax="18", cgst="18", rate="18", total="118"),
        row(kind="credit_note", doc_no="CB-1", original_no="FAB-1", order_id="OD1", state="KARNATAKA", taxable="10", tax="1.8", cgst="1.8", rate="18", total="11.80"),
        row(kind="debit_note", doc_no="DB-1", order_id="OD1", state="KARNATAKA", taxable="10", tax="1.8", cgst="1.8", rate="18", total="11.80"),
        row(kind="pending", order_id="OD2", state="KARNATAKA", taxable="50", tax="9", cgst="9", rate="18", total="59"),
        row(kind="skip", _type="Cancelled", order_id="OD3")])
    kinds = sorted(d.doc_type for d in docs)
    assert kinds == ["invoice", "pending"] and info["cashback_reversed"] == 1
    assert info["not_invoiced"] == {"Cancelled": 1}
    pend = next(d for d in docs if d.doc_type == "pending")
    assert pend.no == "OD2" and "in transit" in pend.warnings[-1]


SHOPIFY_HEAD = ["Name", "Financial Status", "Paid at", "Fulfillment Status", "Currency", "Subtotal", "Shipping", "Taxes", "Total",
                "Discount Amount", "Created at", "Lineitem quantity", "Lineitem name", "Lineitem price", "Lineitem sku",
                "Lineitem taxable", "Billing Name", "Shipping Province", "Cancelled at", "Payment Method", "Refunded Amount", "Id",
                "Lineitem discount", "Tax 1 Name", "Tax 1 Value", "Tax 2 Name", "Tax 2 Value", "Shipping Province Name"]


def _shopify(tmp_path, rows):
    import csv as _csv

    p = tmp_path / "orders_export.csv"
    with p.open("w", newline="") as fh:
        w = _csv.writer(fh)
        w.writerow(SHOPIFY_HEAD)
        for r in rows:
            w.writerow([r.get(h, "") for h in SHOPIFY_HEAD])
    return p


def test_shopify_orders_export(tmp_path):
    """Shopify: order figures on the first row only, discount for the whole order, prices with GST; cancelled not
    invoiced, unfulfilled pending, refunds a credit note, store credit and untaxed lines noted."""
    from app.sales import eco
    from app.sales.eco_formats import SALES_FORMATS, preset

    first = {"Financial Status": "paid", "Fulfillment Status": "fulfilled", "Created at": "2026-04-26 23:43:22 +0530",
             "Shipping Province Name": "Assam", "Shipping": "0.00"}
    rows = [
        # two lines, 10% order discount, IGST 18%: 2196 - 219.60 = 1976.40; the second line not taxable in Shopify
        {**first, "Name": "#K1", "Total": "1976.40", "Taxes": "102.69", "Discount Amount": "219.60", "Lineitem quantity": "1",
         "Lineitem name": "Leave-In 50g", "Lineitem price": "748.00", "Lineitem taxable": "true", "Id": "11",
         "Tax 1 Name": "IGST 18%", "Tax 1 Value": "102.69", "Payment Method": "Razorpay + Shopify Store Credit"},
        {"Name": "#K1", "Lineitem quantity": "1", "Lineitem name": "Serum 50ml", "Lineitem price": "1448.00", "Lineitem taxable": "false"},
        # intra-state, CGST + SGST, partly refunded
        {**first, "Name": "#K2", "Total": "1340.00", "Taxes": "204.40", "Lineitem quantity": "1", "Lineitem name": "Conditioner",
         "Lineitem price": "1340.00", "Lineitem sku": "500", "Lineitem taxable": "true", "Id": "12", "Shipping Province Name": "Karnataka",
         "Tax 1 Name": "CGST 9%", "Tax 1 Value": "102.20", "Tax 2 Name": "SGST 9%", "Tax 2 Value": "102.20", "Refunded Amount": "670.00"},
        {**first, "Name": "#K3", "Total": "500.00", "Taxes": "76.27", "Lineitem quantity": "1", "Lineitem name": "X", "Lineitem price": "500",
         "Cancelled at": "2026-04-27 10:00:00 +0530", "Id": "13", "Tax 1 Name": "IGST 18%", "Tax 1 Value": "76.27"},
        {**first, "Name": "#K4", "Total": "590.00", "Taxes": "90.00", "Lineitem quantity": "1", "Lineitem name": "Y", "Lineitem price": "590",
         "Fulfillment Status": "unfulfilled", "Id": "14", "Tax 1 Name": "IGST 18%", "Tax 1 Value": "90.00"},
    ]
    p = [_shopify(tmp_path, rows)]
    assert eco.detect(p, SALES_FORMATS) == "shopify_orders"
    docs, info = eco.read_sales(p, preset("sales", "shopify_orders"))
    by = {(d.doc_type, d.no): d for d in docs}
    k1 = by[("invoice", "#K1")]
    assert k1.total == Decimal("1976.40") and k1.tax == Decimal("102.69")
    assert k1.lines == {"18": Decimal("570.51"), "0": Decimal("1303.20")}
    assert any("store credit" in w for w in k1.warnings) and any("no GST" in w for w in k1.warnings)
    k2 = by[("invoice", "#K2")]
    assert k2.total == Decimal("1340.00") and k2.tax == Decimal("204.40") and k2.state == "29" and k2.lines == {"18": Decimal("1135.60")}
    cn = by[("credit_note", "#K2-R")]
    assert cn.original_no == "#K2" and cn.total == Decimal("670.00") and cn.tax == Decimal("102.20")
    assert by[("pending", "#K4")]
    assert ("invoice", "#K3") not in by and info["not_invoiced"] == {"Cancelled": 1}


def test_product_master_sets_the_rate():
    """The GST rate comes from the product master: a line the channel marked not taxable is posted at the master's rate
    on the same amount; 0% only where the master says exempt / nil; unknown products listed."""
    from app.sales import eco_rules

    cfg = {"products": [{"key": "Serum 50ml", "item": "Serum", "hsn": "33059090", "rate": "18"},
                        {"key": "GIFT-1", "rate": "exempt"}]}
    warn: list = []
    lines = eco_rules.apply_products(cfg, [
        {"taxable": "1303.20", "rate": "0", "gross": "1303.20", "sku": None, "name": "Serum 50ml"},
        {"taxable": "570.51", "rate": "18", "gross": "673.20", "sku": "LEAVE-IN", "name": "Leave-In"},
        {"taxable": "100.00", "rate": "0", "gross": "100.00", "sku": "GIFT-1"},
    ], warn)
    assert lines[0]["rate"] == "18" and lines[0]["taxable"] == "1104.41" and lines[0]["gross"] == "1303.20"
    assert lines[0]["item"] == "Serum" and lines[0]["hsn"] == "33059090"
    assert any("Serum 50ml: the report charged 0% GST, the product master says 18%" in w for w in warn)
    assert any("Not in the product master: LEAVE-IN" in w for w in warn)
    assert lines[2]["exempt"] and eco_rules.zero_rate_problem(lines) is None
    # 0% on a product the master doesn't mark exempt is held
    assert "0% GST on X" in eco_rules.zero_rate_problem([{"taxable": "50", "rate": "0", "sku": "X"}])


def test_channel_settings_shape_the_reading():
    """Per channel: the invoice date column, repeated-total rule, tolerance, inclusive flag; company defaults."""
    from app.sales import eco_rules
    from app.sales.eco_formats import preset

    cfg = {"inclusive_default": False, "tolerance": 2,
           "channels": {"Myntra": {"date_column": "Order_Created_Date", "repeated_total": "no", "inclusive": True,
                                   "operators": {"29aaecm9636p1zj": "Myntra-KA"}}}}
    ch = eco_rules.channel(cfg, "Myntra")
    assert ch["inclusive"] and ch["repeated_total"] == "no" and ch["tolerance"] == Decimal("2")
    assert ch["operators"] == {"29AAECM9636P1ZJ": "Myntra-KA"}
    assert eco_rules.channel(cfg, "Amazon")["inclusive"] is False  # the company default
    f = eco_rules.with_channel(preset("sales", "myntra_sales"), ch)
    assert f["parts"][0]["fields"]["doc_date"][0] == "Order_Created_Date" and f["repeated_total"] == "no"
    # rows repeating one total are summed as they are when the channel says they don't repeat it
    rows = [row(doc_no="F-1", taxable=100, tax=18, total=236, rate=18), row(doc_no="F-1", taxable=100, tax=18, total=236, rate=18)]
    assert eco.build_docs(rows, "auto")[0][0].total == Decimal("236")
    assert eco.build_docs(rows, "no")[0][0].total == Decimal("472")


def test_cashback_reversed_a_month_later_is_not_dropped():
    """Same month: the debit note and the cash-back credit note are both dropped. A month apart: both stay (the
    company's setting then nets the debit note into the order's next credit note, or posts it as a debit note)."""
    rows = [row(kind="credit_note", doc_no="CB-1", doc_date="28-04-2026", order_id="O9", taxable=100, tax=18, total=118, rate=18),
            row(kind="debit_note", doc_no="DB-1", doc_date="03-05-2026", order_id="O9", taxable=100, tax=18, total=118, rate=18)]
    docs, info = eco.build_docs(rows)
    assert {d.doc_type for d in docs} == {"credit_note", "debit_note"} and not info.get("cashback_reversed")
    rows[1].values["doc_date"] = "29-04-2026"
    docs, info = eco.build_docs(rows)
    assert not docs or all(d.doc_type not in ("credit_note", "debit_note") for d in docs)
