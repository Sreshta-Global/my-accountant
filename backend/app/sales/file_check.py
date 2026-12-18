"""Step 1 of a marketplace upload: the file alone, before anything is compared with Zoho (or Tally).

Per month and seller GSTIN, invoices and credit notes apart: count, taxable value, CGST, SGST, IGST, cess, discount and
shipping (as the report shows them), invoice value, TCS and TDS; the net (invoices less credit notes) with TCS / TDS at
the company's rates beside the report's; the same split by GST rate, by HSN (GSTR-1 Table 12) and by ship-to state (place
of supply); the report's own figures beside what will be posted, with the difference; and the warnings that come from the
file and the company's settings (nothing from Zoho). Every invoice / credit note line is listed for the Excel download.

"As posted" is what the app will send: each line's taxable value at the GST rate (the product master's where it has one),
CGST + SGST when the place of supply is the seller's state, IGST otherwise. "As reported" is the report's own columns.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SalesBatch, SalesInvoice

ZERO = Decimal(0)
CENT = Decimal("0.01")
AMOUNTS = ("taxable", "cgst", "sgst", "igst", "cess", "tax", "value", "discount", "shipping", "tcs", "tds",
           "r_taxable", "r_tax", "r_value")


def d(v) -> Decimal:
    try:
        return Decimal(str(v)) if v not in (None, "") else ZERO
    except Exception:  # noqa: BLE001
        return ZERO


def m(v: Decimal) -> str:
    return str(v.quantize(CENT))


def _lines(x: SalesInvoice) -> list[dict]:
    """Each line as posted: taxable, rate, tax split by place of supply."""
    ex = x.extracted or {}
    out = []
    for ln in x.lines or []:
        t, r = d(ln.get("taxable")), d(ln.get("rate"))
        if x.inter_state:
            cg = sg = ZERO
            ig = (t * r / 100).quantize(CENT)
        else:  # each half at half the rate, as Zoho and the GST return work it out
            cg = sg = (t * r / 200).quantize(CENT)
            ig = ZERO
        tax = cg + sg + ig
        hsn = str(ln.get("hsn") or ((ex.get("hsn") or [""])[0] if ex.get("hsn") else "") or "")
        out.append({"taxable": t, "rate": str(r.normalize()) if r else "0", "tax": tax, "cgst": cg, "sgst": sg, "igst": ig,
                    "hsn": hsn, "qty": d(ln.get("qty")), "sku": ln.get("sku"), "name": ln.get("name")})
    return out


def file_check(db: Session, b: SalesBatch) -> dict:
    from app.sales import eco_rules
    from app.sales.eco_service import compared, rule_problems, run_stoppers, settings

    cfg = settings(db, b.org_id)
    mp = (b.stats or {}).get("marketplace")
    rt = eco_rules.rates(cfg, mp)
    docs = db.scalars(select(SalesInvoice).where(SalesInvoice.batch_id == b.id).order_by(SalesInvoice.id)).all()
    blank = dict.fromkeys(AMOUNTS, ZERO)
    summary: dict[tuple, dict] = {}
    by_rate: dict[tuple, dict] = {}
    by_hsn: dict[tuple, dict] = {}
    by_state: dict[tuple, dict] = {}
    warn: dict[str, int] = defaultdict(int)
    lines_out: list[dict] = []
    held = 0
    for x in docs:
        ex = x.extracted or {}
        if x.doc_type == "pending" or ex.get("pending"):
            warn["In transit (pending): not invoiced yet, checked again with next month's report"] += 1
            continue
        if x.doc_type not in ("invoice", "credit_note"):
            warn["Debit notes reversing a credit note: listed, not counted"] += 1
            continue
        month = x.invoice_date.strftime("%Y-%m") if x.invoice_date else "no date"
        gstin = ex.get("seller_gstin") or "not known"
        sign = -1 if x.doc_type == "credit_note" else 1
        ls = _lines(x)
        rep = ex.get("reported") or {"taxable": ex.get("taxable"), "tax": ex.get("tax"), "total": str(x.total or 0)}
        row = summary.setdefault((month, gstin, x.doc_type), {"month": month, "gstin": gstin, "doc_type": x.doc_type, "n": 0, **blank})
        row["n"] += 1
        tax = sum((ln["tax"] for ln in ls), ZERO)
        vals = {"taxable": sum((ln["taxable"] for ln in ls), ZERO), "cgst": sum((ln["cgst"] for ln in ls), ZERO),
                "sgst": sum((ln["sgst"] for ln in ls), ZERO), "igst": sum((ln["igst"] for ln in ls), ZERO), "cess": d(x.cess),
                "tax": tax, "value": d(x.total), "discount": d(rep.get("discount")), "shipping": d(rep.get("shipping")),
                "tcs": d(ex.get("tcs")), "tds": d(ex.get("tds")), "r_taxable": d(rep.get("taxable")), "r_tax": d(rep.get("tax")),
                "r_value": d(rep.get("total"))}
        for k, v in vals.items():
            row[k] += v
        for ln in ls:
            kr = (month, gstin, ln["rate"], x.doc_type)
            rr = by_rate.setdefault(kr, {"month": month, "gstin": gstin, "rate": ln["rate"], "doc_type": x.doc_type, "taxable": ZERO,
                                         "cgst": ZERO, "sgst": ZERO, "igst": ZERO})
            kh = (gstin, ln["hsn"] or "no HSN", ln["rate"])
            hh = by_hsn.setdefault(kh, {"gstin": gstin, "hsn": kh[1], "rate": ln["rate"], "qty": ZERO, "taxable": ZERO, "cgst": ZERO,
                                        "sgst": ZERO, "igst": ZERO})
            ks = (gstin, x.place_of_supply or "not known")
            ss = by_state.setdefault(ks, {"gstin": gstin, "state": ks[1], "n": 0, "taxable": ZERO, "cgst": ZERO, "sgst": ZERO,
                                          "igst": ZERO})
            for k in ("taxable", "cgst", "sgst", "igst"):
                rr[k] += ln[k]
                hh[k] += sign * ln[k]
                ss[k] += sign * ln[k]
            hh["qty"] += sign * ln["qty"]
            lines_out.append({"month": month, "gstin": gstin, "doc_type": x.doc_type, "no": x.invoice_no, "date":
                              x.invoice_date.isoformat() if x.invoice_date else None, "original": x.ref_invoice_no,
                              "order": x.order_id, "state": x.place_of_supply, "sku": ln["sku"], "item": ln["name"], "hsn": ln["hsn"],
                              "qty": m(ln["qty"]), "rate": ln["rate"], "taxable": m(ln["taxable"]), "cgst": m(ln["cgst"]),
                              "sgst": m(ln["sgst"]), "igst": m(ln["igst"]), "source": ex.get("from_rows")})
        if ls:
            by_state[(gstin, x.place_of_supply or "not known")]["n"] += 1
        # warnings from the file and the settings only
        probs = rule_problems(db, x)
        if probs:
            held += 1
        for p in probs:
            warn[p.split(":")[0][:100]] += 1
        for w in x.warnings or []:
            if w.startswith("The report's invoice value") or w.startswith("GST in the report"):
                warn["Report amounts that don't add up"] += 1
            elif "product master says" in w:
                warn["GST rate in the report differs from the product master (posted at the master's rate)"] += 1
            elif w.startswith("Not in the product master"):
                warn["Products not in the product master (posted with the report's details)"] += 1
            elif "The report charged" in w:
                warn["Report's IGST / CGST+SGST doesn't match the place of supply (posted by place of supply)"] += 1
        if abs(vals["value"] - vals["r_value"]) > CENT and vals["r_value"]:
            warn["Invoice value differs from the report (rounding or product master)"] += 1
    read = (b.stats or {}).get("read") or {}
    for t, n in (read.get("not_invoiced") or {}).items():
        warn[f"Not invoiced in the report: {t}"] += n
    for t, n in (read.get("unknown_types") or {}).items():
        warn[f"Row type nobody has named yet (left out): {t}"] += n
    if read.get("cashback_reversed"):
        warn["Cash back reversed by a debit note in the same file: both left out"] += read["cashback_reversed"]
    if read.get("cancelled_in_file"):
        warn["Invoices cancelled in the same file: left out"] += read["cancelled_in_file"]

    def out(r: dict) -> dict:
        return {k: (m(v) if isinstance(v, Decimal) else v) for k, v in r.items()}

    rows = []
    for k in sorted(summary):
        r = summary[k]
        r["diff_taxable"] = r["taxable"] - r["r_taxable"]
        r["diff_tax"] = r["tax"] - r["r_tax"]
        r["diff_value"] = r["value"] - r["r_value"]
        rows.append(out(r))
    net: dict[tuple, dict] = {}
    for (month, gstin, typ), r in summary.items():
        n = net.setdefault((month, gstin), {"month": month, "gstin": gstin, **{k: ZERO for k in AMOUNTS if not k.startswith("r_")}})
        s = -1 if typ == "credit_note" else 1
        for k in n:
            if k not in ("month", "gstin"):
                n[k] += s * r[k]
    nets = []
    for k in sorted(net):
        r = net[k]
        r["tcs_rate"] = (r["taxable"] * Decimal(str(rt["tcs"])) / 100).quantize(CENT)
        r["tds_rate"] = (r["taxable"] * Decimal(str(rt["tds"])) / 100).quantize(CENT)
        nets.append(out(r))
    return {"rows": rows, "net": nets,
            "by_rate": [out(by_rate[k]) for k in sorted(by_rate, key=lambda k: (k[0], k[1], float(k[2]), k[3]))],
            "by_hsn": [out(by_hsn[k]) for k in sorted(by_hsn, key=lambda k: (k[0], k[1], float(k[2])))],
            "by_state": [out(by_state[k]) for k in sorted(by_state)],
            "warnings": [{"text": t, "count": n} for t, n in sorted(warn.items(), key=lambda kv: -kv[1])],
            "stopped": run_stoppers(db, b), "held": held, "rates": rt, "lines": lines_out,
            "compared": compared(b)}
