"""Shopify's order export (Orders › Export, CSV) turned into a plain sales table the format reader maps like any other.

Shopify gives one row per line item. The order's own figures (total, taxes, discount, shipping, status, addresses) are
on the first row only. Prices include GST, the discount is given for the whole order, and the tax for the whole order
(by name, e.g. "IGST 18%" or "CGST 9%" + "SGST 9%"). So each order is worked out here:
- a line's value = quantity x price less its own discount, less its share of the order discount (by value);
  shipping is one more line;
- GST is taken out of each taxable line at the order's rate; a line Shopify marks not taxable carries none;
- the lines add up to Shopify's total, and their GST to Shopify's taxes (a rounding paisa goes on the largest line);
- cancelled orders are not invoiced; orders not yet fulfilled are in transit (pending);
- a refunded amount becomes a credit note against the order (its date isn't in the export);
- store credit used on the order is noted: its amount isn't in the export.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.sales.eco_read import clean, num

ZERO = Decimal(0)
P = Decimal("0.01")

HEADER = ["Order", "Order Date", "Doc Type", "Original Order", "Order Id", "Ship To State", "Customer", "SKU", "Item", "Qty",
          "Line Taxable", "Line Tax", "Line Rate", "Line Total", "Note", "Line Discount", "Line Shipping"]


def hkey(v) -> str:
    return re.sub(r"[^a-z0-9]", "", str(v or "").lower())


def looks_like(header: list) -> bool:
    keys = {hkey(h) for h in header if h}
    return {"name", "lineitemprice", "financialstatus", "taxes", "total"} <= keys


def _rate(first: dict) -> tuple[Decimal | None, bool]:
    """(the order's GST rate, one rate only?) from the Tax n Name columns."""
    rates = []
    for i in range(1, 6):
        name = first.get(f"tax{i}name") or ""
        m = re.search(r"(IGST|CGST|SGST|UTGST|GST)\D*([\d.]+)\s*%", str(name), re.I)
        if not m or not num(first.get(f"tax{i}value")):
            continue
        r = Decimal(m[2])
        rates.append(r if m[1].upper() in ("IGST", "GST") else r * 2)
    if not rates:
        return None, True
    return max(rates), len(set(rates)) == 1


def _q(x: Decimal) -> Decimal:
    return x.quantize(P, ROUND_HALF_UP)


def orders_table(rows: list[list[Any]]) -> list[list[Any]]:
    """Shopify's rows (header first) -> [HEADER, rows...] with one row per line (and per refund line)."""
    if not rows:
        return rows
    head = [hkey(h) for h in rows[0]]

    def rec(r):
        return {head[i]: (r[i] if i < len(r) else None) for i in range(len(head))}

    orders: dict[str, list[dict]] = {}
    for r in rows[1:]:
        d = rec(r)
        name = clean(d.get("name"))
        if name:
            orders.setdefault(name, []).append(d)
    out: list[list[Any]] = [HEADER]
    for name, lines in orders.items():
        first = next((x for x in lines if clean(x.get("financialstatus")) or clean(x.get("total"))), lines[0])
        total = num(first.get("total"))
        taxes = num(first.get("taxes"))
        discount = num(first.get("discountamount"))
        shipping = num(first.get("shipping"))
        date = clean(first.get("createdat")) or clean(first.get("paidat"))
        state = (clean(first.get("shippingprovincename")) or clean(first.get("billingprovincename"))
                 or clean(first.get("shippingprovince")) or clean(first.get("billingprovince")))
        customer = clean(first.get("billingname")) or clean(first.get("shippingname"))
        order_id = clean(first.get("id")) or name
        notes = []
        if clean(first.get("cancelledat")):
            kind = "Cancelled"
        elif (clean(first.get("fulfillmentstatus")) or "").lower() not in ("fulfilled",):
            kind = "Unfulfilled"
        else:
            kind = "Sale"
        if "store credit" in (clean(first.get("paymentmethod")) or "").lower():
            notes.append("Paid partly with Shopify store credit; the amount isn't in the order export. Book it as a Sales "
                         "Discount credit note (amount from the order's transactions in Shopify)")
        rate, one_rate = _rate(first)
        if not one_rate:
            notes.append("The order carries more than one GST rate; each line was given the highest. Check the lines")
        items = []
        for x in lines:
            qty = num(x.get("lineitemquantity")) or Decimal(1)
            gross = qty * num(x.get("lineitemprice")) - num(x.get("lineitemdiscount"))
            taxable_flag = (clean(x.get("lineitemtaxable")) or "true").lower() != "false"
            items.append({"sku": clean(x.get("lineitemsku")) or clean(x.get("lineitemname")), "item": clean(x.get("lineitemname")),
                          "qty": qty, "gross": gross, "taxable": taxable_flag, "list": qty * num(x.get("lineitemprice"))})
        line_disc = sum((num(x.get("lineitemdiscount")) for x in lines), ZERO)
        alloc = max(discount - line_disc, ZERO)
        base = sum((i["gross"] for i in items), ZERO)
        for i in items:
            i["net"] = _q(i["gross"] - (alloc * i["gross"] / base if base else ZERO))
        if shipping:
            items.append({"sku": "Shipping", "item": "Shipping charges", "qty": Decimal(1), "net": shipping, "taxable": True,
                          "shipping": True})
        # the lines add up to Shopify's total
        diff = total - sum((i["net"] for i in items), ZERO)
        if items and diff and abs(diff) <= Decimal("1"):
            max(items, key=lambda i: i["net"])["net"] += diff
        elif items and diff:
            notes.append(f"Shopify's total {total} isn't the lines' value {total - diff} (after the discount): check the order")
        r = rate if (rate and taxes) else ZERO
        for i in items:
            i["tax"] = _q(i["net"] * r / (100 + r)) if (i["taxable"] and r) else ZERO
        tdiff = taxes - sum((i["tax"] for i in items), ZERO)
        taxed = [i for i in items if i["tax"]]
        if taxed and tdiff and abs(tdiff) <= Decimal("1"):
            max(taxed, key=lambda i: i["net"])["tax"] += tdiff
        elif tdiff:
            notes.append(f"Shopify's taxes {taxes} differ from GST worked out at {r}% ({taxes - tdiff}): check the rate")
        untaxed = [i["item"] or i["sku"] for i in items if i["net"] and not i["tax"]]
        if untaxed:
            notes.append(f"Shopify charged no GST on {', '.join(str(x) for x in untaxed)[:150]} (marked not taxable there). The GST "
                         "rate comes from the product master; check the product's tax setting in Shopify")
        note = "; ".join(notes) or None
        for i in items:
            rr = r if i["tax"] else ZERO
            disc = _q(i["list"] - i["net"]) if "list" in i else ZERO
            out.append([name, date, kind, None, order_id, state, customer, i["sku"], i["item"], i["qty"],
                        i["net"] - i["tax"], i["tax"], rr, i["net"], note, max(disc, ZERO), i["net"] if i.get("shipping") else ZERO])
        refunded = num(first.get("refundedamount"))
        if refunded > 0 and kind != "Cancelled" and total:
            share = refunded / total
            for i in items:
                net = _q(i["net"] * share)
                tax = _q(i["tax"] * share)
                out.append([f"{name}-R", None, "Refund", name, order_id, state, customer, i["sku"], i["item"], i["qty"],
                            net - tax, tax, r if tax else ZERO, net,
                            "Refund from Shopify's order export: its date isn't in the export, set the credit note's date", ZERO,
                            net if i.get("shipping") else ZERO])
    return out
