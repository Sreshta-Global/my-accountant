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
