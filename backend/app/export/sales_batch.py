"""A sales batch as an Excel workbook: a Summary sheet, then one sheet per document type (Invoices, Credit notes,
Debit notes), each row with its status in the app and in Zoho, and why it was held or skipped."""

from __future__ import annotations

import io
from collections import Counter
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.export.zoho_bills import STATES
from app.models import Customer, LedgerAccount, Org, SalesBatch, SalesInvoice, ZohoPost
from app.sales import service

STATUS = {"draft": "To review", "held": "Held", "approved": "Approved", "skipped": "Skipped (rejected)", "posted": "Posted to Zoho"}
SHEETS = [("invoice", "Invoices"), ("credit_note", "Credit notes"), ("debit_note", "Debit notes")]
HEAD = ["#", "Number", "Date", "Original invoice", "Order ID", "Customer", "Customer GSTIN", "Seller GSTIN", "Seller state",
        "Place of supply", "Zoho state code", "Inter-state", "Taxable value", "GST", "Cess", "Round off", "Report total", "Zoho total",
        "Total check", "TCS", "TDS", "HSN", "Income account", "Status", "Zoho", "Zoho number", "Zoho error", "Why held / skipped", "Warnings"]
MONEY = {"Taxable value", "GST", "Cess", "Round off", "Report total", "Zoho total", "TCS", "TDS"}
FILL = {"Approved": "E8F5E9", "Posted to Zoho": "D7EEDB", "Skipped (rejected)": "FDECEA", "To review": "FFF8E1", "Held": "FFE0B2"}


def _state_names() -> dict[str, str]:
    from app.sales.eco_read import _NAMES

    out: dict[str, str] = {}
    for name, code in _NAMES.items():
        out.setdefault(code, name.title().replace(" And ", " and "))
    return out


NAMES = _state_names()


def _zoho_total(inv: SalesInvoice, p: ZohoPost | None):
    """(Zoho's total, its number): from the posting's answer, or the document Zoho already had."""
    if p and p.status == "posted" and (p.response or {}).get("total") is not None:
        return p.response["total"], p.response.get("number")
    z = (inv.extracted or {}).get("in_zoho") or {}
    if z.get("total") is not None:
        return z["total"], z.get("invoice_number") or z.get("creditnote_number")
    return None, None


def _n(x) -> float | None:
    if x in (None, ""):
        return None
    return float(Decimal(str(x)))


def _why(db: Session, inv: SalesInvoice) -> str:
    out = []
    ex = inv.extracted or {}
    if ex.get("in_zoho"):
        out.append("Already in Zoho")
    if inv.status == "draft":
        out += service.problems(db, inv)
    if inv.duplicate_of and not inv.duplicate_ok:
        out.append("Duplicate of another document in the app")
    if inv.status == "skipped" and ex.get("in_zoho"):
        out = ["Already in Zoho"] + [x for x in out if x != "Already in Zoho"]
    if inv.status == "skipped" and inv.notes:
        out.append(f"Note: {inv.notes}")
    return "; ".join(dict.fromkeys(out))


def _hsn(db: Session, inv: SalesInvoice) -> list[str]:
    if inv.source == "eco":
        from app.sales.eco_service import hsn_codes

        return hsn_codes(db, inv)
    return [x for x in ((inv.extracted or {}).get("hsn") or []) if isinstance(x, str)]


def build(db: Session, b: SalesBatch) -> bytes:
    invs = db.scalars(select(SalesInvoice).where(SalesInvoice.batch_id == b.id).order_by(SalesInvoice.id)).all()
    customers = {c.id: c.name for c in db.scalars(select(Customer).where(Customer.org_id == b.org_id))}
    accounts = {a.id: a.name for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == b.org_id))}
    posts: dict[int, ZohoPost] = {}
    if invs:
        for p in db.scalars(select(ZohoPost).where(ZohoPost.entity_type == "sales_invoice",
                                                   ZohoPost.entity_id.in_([i.id for i in invs]),
                                                   ZohoPost.action.in_(("invoice", "creditnote"))).order_by(ZohoPost.id)):
            posts[p.entity_id] = p  # the latest attempt wins
    org = db.get(Org, b.org_id)

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    bold = Font(bold=True)
    ws.append([b.name])
    ws["A1"].font = Font(bold=True, size=13)
    st = b.stats or {}
    ws.append(["Company (Zoho org)", org.name if org else ""])
    ws.append(["Source", {"eco": f"Marketplace report ({st.get('marketplace') or ''})", "gstr1": "GSTR-1", "upload": "Invoice files"}.get(b.source, b.source)])
    ws.append(["Files", ", ".join(st.get("files") or [])])
    ws.append(["Created", b.created_at.strftime("%d-%m-%Y %H:%M") if b.created_at else ""])
    ws.append([])
    ws.append(["Document", "Status", "Count", "Total"])
    for c in ws[ws.max_row]:
        c.font = bold
    tally: Counter = Counter()
    totals: dict = {}
    for inv in invs:
        why = _why(db, inv)
        s = STATUS["held" if inv.status == "draft" and why else inv.status] if inv.status in STATUS else inv.status
        if why and inv.status in ("draft", "skipped"):
            s = f"{s}: {why.split('; ')[0].split(':')[0]}"[:120]
        k = (inv.doc_type or "invoice", s)
        tally[k] += 1
        totals[k] = totals.get(k, Decimal(0)) + (inv.total or Decimal(0))
    names = dict(SHEETS)
    for (doc, s), n in sorted(tally.items()):
        ws.append([names.get(doc, doc), s, n, float(totals[(doc, s)])])
        ws.cell(ws.max_row, 4).number_format = "#,##0.00"
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 40
    ws.column_dimensions["D"].width = 16

    head_fill = PatternFill("solid", fgColor="E8EEF7")
    if b.source == "eco":
        from app.sales.eco_service import dry_run

        dr = dry_run(db, b)
        sh = wb.create_sheet("Dry run")
        cols = [("month", "Month"), ("gstin", "Seller GSTIN"), ("inv_n", "Invoices to post"), ("inv", "Invoice value"),
                ("cn_n", "Credit notes to post"), ("cn", "Credit note value"), ("in_zoho_n", "Already in Zoho"), ("in_zoho", "Value in Zoho"),
                ("held_n", "Held"), ("held", "Held value"), ("out_n", "Left out"), ("out", "Left out value"), ("pending_n", "In transit"),
                ("report", "Report net total"), ("difference", "Difference"), ("taxable", "Net taxable"), ("tcs", "TCS (report)"),
                ("tcs_rate", f"TCS at {dr['rates']['tcs']}%"), ("tds", "TDS (report)"), ("tds_rate", f"TDS at {dr['rates']['tds']}%")]
        sh.append([c[1] for c in cols])
        for c in sh[1]:
            c.font, c.fill, c.alignment = bold, head_fill, Alignment(wrap_text=True, vertical="top")
        for r in dr["rows"]:
            sh.append([_n(r[k]) if isinstance(r[k], str) and k not in ("month", "gstin") else r[k] for k, _ in cols])
            for j, (k, _) in enumerate(cols, 1):
                if k not in ("month", "gstin") and not k.endswith("_n"):
                    sh.cell(sh.max_row, j).number_format = "#,##0.00"
            if r["difference"] not in ("0.00", "-0.00"):
                sh.cell(sh.max_row, 15).fill = PatternFill("solid", fgColor="FDECEA")
        sh.append([])
        sh.append(["Warnings", "Count"])
        sh.cell(sh.max_row, 1).font = bold
        for w in dr["warnings"]:
            sh.append([w["text"], w["count"]])
        sh.column_dimensions["A"].width = 60
        sh.column_dimensions["B"].width = 18
    for doc, title in SHEETS:
        rows = [x for x in invs if (x.doc_type or "invoice") == doc]
        if not rows and doc == "debit_note":
            continue
        sh = wb.create_sheet(title)
        sh.append(HEAD)
        for c in sh[1]:
            c.font, c.fill, c.alignment = bold, head_fill, Alignment(wrap_text=True, vertical="top")
        sh.freeze_panes = "C2"
        for i, inv in enumerate(rows, 1):
            taxable, tax = service.computed(inv)
            ex = inv.extracted or {}
            p = posts.get(inv.id)
            why = _why(db, inv)
            status = STATUS["held" if inv.status == "draft" and why else inv.status] if inv.status in STATUS else inv.status
            zt, znum = _zoho_total(inv, p)
            check = ""
            if zt is not None and inv.total is not None:
                d = Decimal(str(zt)) - inv.total
                check = "OK" if abs(d) <= Decimal("0.01") else f"Differs by {d:+.2f}"
            seller = (ex.get("seller_gstin") or "")[:2]
            hsn = ", ".join(_hsn(db, inv))
            sh.append([i, inv.invoice_no, inv.invoice_date, inv.ref_invoice_no, inv.order_id,
                       customers.get(inv.customer_id) or inv.customer_name, inv.customer_gstin, ex.get("seller_gstin"),
                       f"{NAMES.get(seller, seller)} ({STATES.get(seller, '')})" if seller else "",
                       NAMES.get(inv.place_of_supply or "", inv.place_of_supply), STATES.get(inv.place_of_supply or "", ""),
                       "Yes" if inv.inter_state else "No",
                       _n(taxable), _n(tax), _n(inv.cess), _n(inv.adjustment), _n(inv.total), _n(zt), check,
                       _n(ex.get("tcs")), _n(ex.get("tds")), hsn, accounts.get(inv.account_id), status,
                       {"posted": "Posted", "posting": "Posting (unconfirmed)", "failed": "Failed"}.get(p.status, p.status) if p else "",
                       znum or "", (p.error or "") if p and p.status == "failed" else "", why, "; ".join(inv.warnings or [])])
            if check.startswith("Differs"):
                sh.cell(sh.max_row, HEAD.index("Total check") + 1).fill = PatternFill("solid", fgColor="FDECEA")
            r = sh.max_row
            sh.cell(r, 3).number_format = "DD-MM-YYYY"
            for j, h in enumerate(HEAD, 1):
                if h in MONEY:
                    sh.cell(r, j).number_format = "#,##0.00"
            if status in FILL:
                sh.cell(r, HEAD.index("Status") + 1).fill = PatternFill("solid", fgColor=FILL[status])
        widths = {"#": 5, "Number": 18, "Date": 11, "Customer": 26, "Seller state": 18, "Place of supply": 16, "Total check": 16, "Why held / skipped": 50, "Warnings": 50, "Zoho error": 40,
                  "Income account": 22, "Original invoice": 18, "Order ID": 20, "Customer GSTIN": 17, "Seller GSTIN": 17}
        for j, h in enumerate(HEAD, 1):
            sh.column_dimensions[get_column_letter(j)].width = widths.get(h, 13)
        if rows:
            sh.auto_filter.ref = f"A1:{get_column_letter(len(HEAD))}{sh.max_row}"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
