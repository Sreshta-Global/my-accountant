"""Invoice-wise report of a marketplace settlement: which receipt paid which invoice, for how much and how it was
matched, what stayed as advance, and totals that tie to the settlement. Reads the app's own posting records and Zoho's
invoices and receipts as they are now; writes nothing."""
from __future__ import annotations

import io
import re
from collections import defaultdict
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from app.bills.service import norm_no

ZERO = Decimal(0)
ORDER_NOTE = re.compile(r"order id:\s*([^;\n]+)", re.I)


def D(v) -> Decimal:
    return Decimal(str(v or 0))


def build(payouts: list[dict], posts: list[dict], invoices: list[dict], payments: list[dict], creditnotes: dict) -> dict:
    """payouts: {id, ref, date, orders}; posts: the app's posted entries {entity_id, action, path, body};
    invoices: the marketplace customer's Zoho invoices; payments: its Zoho receipts; creditnotes: id -> number.
    Returns the three sheets as rows."""
    inv = {i["invoice_id"]: i for i in invoices}
    inv_by_no = {norm_no(i["invoice_number"]): i for i in invoices}
    pay_by_id = {str(p["payment_id"]): p for p in payments}
    pay_by_ref = defaultdict(list)
    for p in payments:
        pay_by_ref[p.get("reference_number") or ""].append(p)
    pout = {p["id"]: p for p in payouts}

    def order_of(i: dict, payout: dict | None) -> str:
        ids = [o.get("order_id") for o in (payout or {}).get("orders") or []
               if o.get("doc_no") and norm_no(o["doc_no"]) == norm_no(i["invoice_number"]) and o.get("order_id")]
        m = ORDER_NOTE.search(i.get("notes") or "")
        return ", ".join(dict.fromkeys(ids + ([m.group(1).strip()] if m else [])))

    def receipt_of(ref: str, when: str | None, amount) -> dict | None:
        c = pay_by_ref.get(ref) or []
        return next((p for p in c if p.get("date") == when and D(p["amount"]) == D(amount)), c[0] if c else None)

    rows = []
    touched: set = set()
    for x in posts:
        b, payout = x["body"] or {}, pout.get(x["entity_id"])
        if x["action"].startswith("payment"):
            r = receipt_of(b.get("reference_number") or "", b.get("date"), b.get("amount"))
            docs = {norm_no(o["doc_no"]) for o in (payout or {}).get("orders") or [] if o.get("doc_no")}
            for a in b.get("invoices") or []:
                i = inv.get(a["invoice_id"])
                if not i:
                    continue
                how = "Invoice number in the settlement" if norm_no(i["invoice_number"]) in docs else "Oldest first (FIFO)"
                rows.append((i, payout, b.get("reference_number"), r, D(a["amount_applied"]), b.get("date"), how))
        elif x["action"].startswith("fifo"):
            for a in b.get("invoice_payments") or []:
                r = pay_by_id.get(str(a["payment_id"]))
                i = inv.get((re.search(r"/invoices/([^/]+)/", x["path"] or "") or [None, None])[1])
                if i:
                    rows.append((i, payout, (r or {}).get("reference_number"), r, D(a["amount_applied"]), (r or {}).get("date"),
                                 "Oldest first (FIFO), from the receipt's advance"))
        elif x["action"].startswith("cn"):
            cn = creditnotes.get((re.search(r"/creditnotes/([^/]+)/", x["path"] or "") or [None, None])[1], "")
            for a in b.get("invoices") or []:
                i = inv.get(a["invoice_id"])
                if i:
                    rows.append((i, payout, (payout or {}).get("ref"), None, D(a["amount_applied"]), (payout or {}).get("date"),
                                 f"Credit note {cn}".strip()))
    out = []
    for i, payout, ref, r, amt, when, how in rows:
        touched.add(i["invoice_id"])
        out.append({"Invoice no": i["invoice_number"], "Invoice date": i.get("date"), "Order id": order_of(i, payout),
                    "Invoice value": D(i.get("total")), "Payout / UTR": ref or (payout or {}).get("ref"),
                    "Zoho receipt": (r or {}).get("payment_number") or "", "Amount matched": amt, "Date of receipt": when,
                    "How matched": how, "Balance left": D(i.get("balance")), "Status": status(i)})
    # orders of the payouts whose invoice was already paid in Zoho before the app (nothing posted for them)
    seen = {r["Invoice no"] for r in out}
    for p in payouts:
        for o in p.get("orders") or []:
            i = inv_by_no.get(norm_no(o.get("doc_no") or "")) if o.get("doc_no") else None
            if i and i["invoice_id"] not in touched and i["invoice_number"] not in seen:
                seen.add(i["invoice_number"])
                out.append({"Invoice no": i["invoice_number"], "Invoice date": i.get("date"), "Order id": order_of(i, p),
                            "Invoice value": D(i.get("total")), "Payout / UTR": p["ref"], "Zoho receipt": "",
                            "Amount matched": ZERO, "Date of receipt": p.get("date"), "How matched": "Already received in Zoho",
                            "Balance left": D(i.get("balance")), "Status": status(i)})
    out.sort(key=lambda r: (r["Invoice date"] or "", r["Invoice no"], r["Date of receipt"] or ""))

    # receipt money that no invoice took: each receipt's unused amount now, with the payout's orders no invoice matched
    nm = []
    refs = {p["ref"][:50]: p for p in payouts}
    for p in payments:
        left = D(p.get("unused_amount"))
        payout = refs.get(p.get("reference_number") or "")
        if left <= 0 or not payout:
            continue
        loose = [o for o in payout.get("orders") or [] if not (o.get("doc_no") and norm_no(o["doc_no"]) in inv_by_no)]
        nm.append({"Payout / UTR": p.get("reference_number"), "Zoho receipt": p.get("payment_number"), "Date of receipt": p.get("date"),
                   "Receipt amount": D(p.get("amount")), "Left as advance": left,
                   "Orders with no Zoho invoice": ", ".join(f"{o.get('order_id') or ''} ({o.get('doc_no') or 'no invoice no'})" for o in loose[:20])
                   + (f" … and {len(loose) - 20} more" if len(loose) > 20 else ""),
                   "Why": "No open invoice dated on or before the receipt was left to take it" if not loose
                   else "The settlement's invoice numbers aren't on any Zoho invoice of this customer"})
    nm.sort(key=lambda r: (r["Date of receipt"] or "", r["Payout / UTR"] or ""))

    mine = [p for p in payments if (p.get("reference_number") or "") in refs]
    recv = sum((D(p["amount"]) for p in mine), ZERO)
    adv = sum((D(p.get("unused_amount")) for p in mine), ZERO)
    by_how = defaultdict(lambda: ZERO)
    for r in out:
        by_how[r["How matched"].split(",")[0] if not r["How matched"].startswith("Credit note") else "Credit notes"] += r["Amount matched"]
    summary = [("Receipts in Zoho for this settlement's payouts", len(mine)), ("Receipt amount", recv)]
    summary += [(f"Matched: {k}", v) for k, v in sorted(by_how.items()) if k != "Already received in Zoho"]
    summary += [("Matched to invoices in all", recv - adv), ("Left as advance", adv),
                ("Invoices already received in Zoho before (count)", sum(1 for r in out if r["How matched"] == "Already received in Zoho")),
                ("Invoices in this report", len({r["Invoice no"] for r in out})),
                ("Of them still open or part paid", len({r["Invoice no"] for r in out if r["Balance left"] > 0}))]
    return {"invoices": out, "not_matched": nm, "summary": summary}


def status(i: dict) -> str:
    bal, total = D(i.get("balance")), D(i.get("total"))
    return "Cleared" if bal <= 0 else ("Open" if bal >= total else "Part paid")


def workbook(rep: dict, title: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append([title])
    ws["A1"].font = Font(bold=True)
    ws.append([])
    for k, v in rep["summary"]:
        ws.append([k, float(v) if isinstance(v, Decimal) else v])
    ws.column_dimensions["A"].width = 52
    ws.column_dimensions["B"].width = 18
    for name, rows in (("Invoice-wise", rep["invoices"]), ("Not matched", rep["not_matched"])):
        s = wb.create_sheet(name)
        if not rows:
            s.append(["Nothing"])
            continue
        head = list(rows[0])
        s.append(head)
        for c in s[1]:
            c.font = Font(bold=True)
        for r in rows:
            s.append([float(v) if isinstance(v, Decimal) else v for v in r.values()])
        for k, h in enumerate(head, 1):
            s.column_dimensions[get_column_letter(k)].width = max(12, min(60, max(len(str(h)), *(len(str(r[h] or "")) for r in rows)) + 2))
        s.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
