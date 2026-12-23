"""Reading an org's bills, expenses and invoices from Zoho for the audit checks (read only: nothing in Zoho changes).

Lists are cheap (200 documents a call); the checks need each document's lines and payments, which is one call per document.
Each document read is kept (ZohoDoc) and read again only when Zoho's last-modified time changes. Zoho limits calls per
day, so a run stops reading at a budget and says how many documents are still to read; the next run carries on.
"""

from __future__ import annotations

import logging
import re
import time
from collections import deque
from datetime import date, datetime, timedelta, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import set_tenant
from app.models import ZohoDoc
from app.zoho.client import ZohoClient, ZohoError

log = logging.getLogger(__name__)
MAX_CALLS = 1500  # per run when the company's Zoho allowance isn't set (app/zoho/usage.py)
PER_MINUTE = 80  # Zoho allows 100 a minute per org
SKIP_STATUS = {"void", "draft"}
LIST = {"bill": ("/bills", "bills", "bill_id"), "invoice": ("/invoices", "invoices", "invoice_id"),
        "expense": ("/expenses", "expenses", "expense_id"), "creditnote": ("/creditnotes", "creditnotes", "creditnote_id"),
        "vendorcredit": ("/vendorcredits", "vendor_credits", "vendor_credit_id")}
DETAIL = {"vendorcredit": "vendor_credit"}  # the key Zoho answers a single document under, where it isn't the kind
PURCHASE = ("bill", "expense", "vendorcredit")


class OutOfCalls(Exception):
    pass


# ---- the document as the checks see it --------------------------------------------------------
def num(v) -> float:
    try:
        return float(str(v).replace(",", "")) if v not in (None, "") else 0.0
    except ValueError:
        return 0.0


def r2(v: float) -> float:
    return round(v + 0.0, 2)


def day(v) -> str | None:
    s = str(v or "")[:10]
    return s if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) else None


def _custom_text(d: dict) -> str:
    return " ".join(f"{c.get('label') or ''} {c.get('value') or c.get('value_formatted') or ''}"
                    for c in d.get("custom_fields") or [] if isinstance(c, dict))


def _line(li: dict, inclusive: bool, fx: float) -> dict:
    pct = num(li.get("tax_percentage"))
    amount = num(li.get("item_total")) if li.get("item_total") not in (None, "") else num(li.get("rate")) * (num(li.get("quantity")) or 1)
    taxable = amount / (1 + pct / 100) if inclusive and pct else amount
    tax = num(li.get("tax_amount")) if li.get("tax_amount") not in (None, "") else taxable * pct / 100
    rc_pct = num(li.get("reverse_charge_tax_percentage"))
    rcm = bool(li.get("reverse_charge_tax_id")) or num(li.get("reverse_charge_tax_amount")) > 0
    exemption = " ".join(str(li.get(k) or "") for k in ("tax_exemption_code", "tax_exemption_reason", "tax_treatment_code")).strip()
    return {"name": (li.get("name") or li.get("description") or "").strip()[:200], "hsn": re.sub(r"\s", "", str(li.get("hsn_or_sac") or "")),
            "account_id": str(li.get("account_id") or ""), "account": li.get("account_name") or "",
            "taxable": r2(taxable * fx), "tax": r2(tax * fx), "tax_pct": pct, "tax_name": li.get("tax_name") or "",
            "tax_id": str(li.get("tax_id") or ""), "itc": li.get("itc_eligibility") or None, "exemption": exemption,
            "type": str(li.get("product_type") or li.get("item_type") or "").lower(), "rcm": rcm,
            "qty": num(li.get("quantity")), "unit": str(li.get("unit") or "").strip(),
            "rcm_tax": r2((num(li.get("reverse_charge_tax_amount")) or taxable * rc_pct / 100) * fx) if rcm else 0.0}


def _money_rows(rows, date_keys=("date", "credited_date", "applied_date"), amount_keys=("amount", "credited_amount", "amount_applied")):
    out = []
    for p in rows or []:
        if not isinstance(p, dict):
            continue
        d = next((day(p.get(k)) for k in date_keys if day(p.get(k))), None)
        a = next((num(p.get(k)) for k in amount_keys if p.get(k) not in (None, "")), 0.0)
        if d and a:
            out.append({"date": d, "amount": a})
    return sorted(out, key=lambda x: x["date"])


def normalise(kind: str, d: dict) -> dict:
    """A Zoho bill, invoice or expense as the checks read it. Amounts in rupees (foreign currency times its exchange rate)."""
    fx = num(d.get("exchange_rate")) or 1.0
    inclusive = bool(d.get("is_inclusive_tax"))
    if kind == "expense" and not d.get("line_items"):  # a one-account expense carries its line on itself
        items = [{**d, "item_total": d.get("sub_total") if d.get("sub_total") not in (None, "") else d.get("amount"),
                  "name": d.get("description") or d.get("account_name")}]
    else:
        items = d.get("line_items") or []
    lines = [_line(li, inclusive, fx) for li in items]
    if kind == "expense":
        for ln in lines:
            if ln["itc"] is None and "is_itc_eligible" in d:
                ln["itc"] = "eligible" if d.get("is_itc_eligible") else "ineligible_others"
    party = d.get("vendor_name") if kind in PURCHASE else d.get("customer_name")
    party_id = d.get("vendor_id") if kind in PURCHASE else d.get("customer_id")
    total = num(d.get("total"))
    pays = [{"date": p["date"], "amount": r2(p["amount"] * fx)} for p in _money_rows(d.get("payments"))]
    credits = [{"date": p["date"], "amount": r2(p["amount"] * fx)} for p in _money_rows(d.get("credits") or d.get("vendor_credits"))]
    rcm = bool(d.get("is_reverse_charge_applied")) or (bool(lines) and all(ln["rcm"] for ln in lines))
    tax_total = num(d.get("tax_total")) * fx if d.get("tax_total") not in (None, "") else sum(ln["tax"] for ln in lines)
    return {
        "kind": kind, "id": str(d.get(LIST[kind][2]) or ""),
        "number": str(d.get("bill_number") or d.get("invoice_number") or d.get("creditnote_number") or d.get("vendor_credit_number")
                      or d.get("reference_number") or ""),
        "date": day(d.get("date")), "due_date": day(d.get("due_date")), "status": str(d.get("status") or "").lower(),
        "party": party or "", "party_id": str(party_id or ""), "gstin": d.get("gst_no") or "",
        "treatment": str(d.get("gst_treatment") or "").lower(), "pos": d.get("place_of_supply") or d.get("destination_of_supply") or "",
        "currency": (d.get("currency_code") or "INR").upper(), "fx": fx,
        "total": r2(total * fx), "balance": r2(num(d.get("balance")) * fx), "tax_total": r2(tax_total), "rcm": rcm,
        "lines": lines, "payments": pays, "credits": credits,
        "text": " ".join(str(d.get(k) or "") for k in ("notes", "terms", "reference_number")) + " " + _custom_text(d),
        "created": day(d.get("created_time")), "modified": str(d.get("last_modified_time") or ""),
        "heads": _heads(d.get("taxes"), fx),
        # the Zoho Location (one per GSTIN of a company registered in several states); "" when locations are off
        "location_id": str(d.get("location_id") or d.get("branch_id") or ""),
        "location_name": d.get("location_name") or d.get("branch_name") or "",
    }


def _heads(taxes, fx: float) -> dict | None:
    """The document's tax split as Zoho states it (taxes: [{tax_name, tax_amount}]), or None when it doesn't."""
    if not taxes:
        return None
    out = {"igst": 0.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0}
    for t in taxes:
        n, a = str(t.get("tax_name") or "").lower(), num(t.get("tax_amount")) * fx
        head = "cess" if "cess" in n else "igst" if "igst" in n else "cgst" if "cgst" in n else "sgst" if ("sgst" in n or "utgst" in n) else None
        if head:
            out[head] = r2(out[head] + a)
    return out if any(out.values()) else None


# ---- reading from Zoho ----------------------------------------------------------------------
class Reader:
    def __init__(self, db: Session, org, z: ZohoClient, budget: int | None = None, progress=None):
        from app.zoho import usage
        self.db, self.org, self.z = db, org, z
        self.limited = budget is None and bool(usage.limit_of(org))
        self.budget = budget or (usage.run_budget(org) if self.limited else MAX_CALLS)
        self.progress = progress or (lambda *_: None)
        self.recent: deque = deque()
        self.read = self.cached = self.pending = 0
        self.stopped: str | None = None
        self.cache = {(d.kind, d.zoho_id): d for d in db.scalars(select(ZohoDoc).where(ZohoDoc.org_id == org.id))}

    def _pace(self) -> None:
        now = time.monotonic()
        while self.recent and now - self.recent[0] > 60:
            self.recent.popleft()
        if len(self.recent) >= PER_MINUTE:
            time.sleep(max(0.0, 60 - (now - self.recent[0])) + 0.5)
        self.recent.append(time.monotonic())

    def _call(self, fn, *a, **kw):
        if self.z.calls >= self.budget:
            if self.limited:
                raise OutOfCalls(f"stopped after {self.z.calls} Zoho calls: today's Zoho allowance for this company is used up "
                                 f"(keeping 10% back); run again tomorrow")
            raise OutOfCalls(f"stopped after {self.z.calls} Zoho calls, this run's limit. Set this company's Zoho calls a day "
                             f"in Admin › Zoho Books to read more in one run")
        self._pace()
        try:
            return fn(*a, **kw)
        except ZohoError as e:
            if e.status == 429:  # Zoho's daily or per-minute limit
                raise OutOfCalls(f"Zoho's API limit was reached ({e})") from None
            raise
        except httpx.HTTPError as e:  # Zoho didn't answer even after retries: stop here, the next run carries on
            raise OutOfCalls(f"Zoho stopped answering ({type(e).__name__}: {e}); what was read is kept, press Run again to carry on") from None

    def contacts(self, kind: str) -> dict[str, dict]:
        try:
            rows = self._call(self.z.get_all, "/contacts", "contacts", contact_type=kind)
        except OutOfCalls as e:  # out of calls: the run carries on with what it has and ends as partial
            self.stopped = self.stopped or str(e)
            self.pending += 1
            return {}
        return {str(r.get("contact_id")): {"treatment": str(r.get("gst_treatment") or "").lower(), "currency": (r.get("currency_code") or "").upper(),
                                           "gstin": r.get("gst_no") or "", "name": r.get("contact_name") or ""} for r in rows}

    def listing(self, kind: str, start: date, end: date) -> list[dict]:
        path, key, _ = LIST[kind]
        if self.stopped:
            self.pending += 1
            return []
        try:
            rows = self._call(self.z.get_all, path, key, date_start=start.isoformat(), date_end=end.isoformat())
        except OutOfCalls as e:  # out of calls before this kind was even listed: partial, the next run lists it
            self.stopped = str(e)
            self.pending += 1
            return []
        return [r for r in rows if str(r.get("status") or "").lower() not in SKIP_STATUS]

    def accounts(self) -> list[dict] | None:
        """The chart of accounts as Zoho lists it; None if it couldn't be read."""
        if self.stopped:
            self.pending += 1
            return None
        try:
            return self._call(self.z.get_all, "/chartofaccounts", "chartofaccounts")
        except OutOfCalls as e:
            self.stopped = str(e)
            self.pending += 1
            return None

    def ledger_entries(self, account_ids: set[str] | None, start: date, end: date) -> tuple[list[dict] | None, str]:
        """The given ledgers' entries (every ledger's for None) from start to end, from Zoho's Account Transactions report (in the shape
        /chartofaccounts/transactions gives); (None, why) if they couldn't all be read."""
        from app.zoho import ledger

        if self.stopped:
            self.pending += 1
            return None, "Zoho calls ran out"
        try:
            rows = ledger.report_rows(lambda path, **kw: self._call(self.z.get, path, **kw), start, end, account_ids)
        except OutOfCalls as e:
            self.stopped = str(e)
            self.pending += 1
            return None, "Zoho calls ran out"
        except ZohoError as e:
            return None, f"Zoho's Account Transactions report couldn't be read ({e})"
        return [ledger.as_txn(r) for r in rows], ""

    def doc(self, kind: str, row: dict) -> dict | None:
        """The full document for a list row: kept copy if Zoho hasn't changed it, else read from Zoho. None once out of calls."""
        zid = str(row.get(LIST[kind][2]) or "")
        have = self.cache.get((kind, zid))
        mod = str(row.get("last_modified_time") or "")
        if have and self.org.locations and "location_id" not in (have.data or {}):
            have_ok = False  # read before locations were kept: read again once to learn its location
        else:
            have_ok = True
        if have and have_ok and (have.modified == mod if mod else num(have.data.get("balance")) == num(row.get("balance")) * (num(row.get("exchange_rate")) or 1)):
            self.cached += 1
            return have.data
        if self.stopped:
            self.pending += 1
            return have.data if have else None
        try:
            d = (self._call(self.z.get, f"{LIST[kind][0]}/{zid}") or {}).get(DETAIL.get(kind, kind)) or {}
            n = normalise(kind, d or row)
            paid = n["total"] - n["balance"]
            if kind in ("bill", "invoice") and "payments" not in d and paid > 0.5:
                rows = (self._call(self.z.get, f"{LIST[kind][0]}/{zid}/payments") or {}).get("payments") or []
                n["payments"] = [{"date": p["date"], "amount": r2(p["amount"] * n["fx"])} for p in _money_rows(rows)]
        except OutOfCalls as e:
            self.stopped = str(e)
            self.pending += 1
            return have.data if have else None
        n["modified"] = mod or n["modified"]
        if have:
            have.data, have.modified, have.number, have.date = n, n["modified"], n["number"], _d(n["date"])
            have.read_at = datetime.now(timezone.utc)
        else:
            have = ZohoDoc(firm_id=self.org.firm_id, org_id=self.org.id, kind=kind, zoho_id=zid, number=n["number"],
                           date=_d(n["date"]), modified=n["modified"], data=n)
            self.db.add(have)
            self.cache[(kind, zid)] = have
        self.read += 1
        if self.read % 50 == 0:  # keep what was read even if the run stops later
            self.db.commit()
            set_tenant(self.db, self.org.firm_id)
        return n

    def docs(self, kind: str, rows: list[dict], label: str, lo: int, hi: int) -> list[dict]:
        out = []
        for i, r in enumerate(rows):
            if i % 25 == 0:
                self.progress(lo + (hi - lo) * i // max(1, len(rows)), f"Reading {label} from Zoho ({i} of {len(rows)})")
                self.keep_count()
            n = self.doc(kind, r)
            if n:
                out.append(n)
        self.keep_count()
        return out

    def keep_count(self) -> None:
        from app.zoho import usage
        try:
            usage.save(self.org)
        except Exception:  # noqa: BLE001 - counting never stops a run
            log.exception("could not keep the Zoho call count")


def _d(s: str | None) -> date | None:
    return date.fromisoformat(s) if s else None


def plus(s: str, days: int) -> str:
    return (date.fromisoformat(s) + timedelta(days=days)).isoformat()
