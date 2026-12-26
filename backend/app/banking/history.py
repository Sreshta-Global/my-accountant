"""What the company booked in Zoho before, read back so Banking can suggest the same again.

Read once a week per company (or on request), the last N months (12 by default) of:
  * the bank accounts' categorized transactions (GET /banktransactions, newest first): the payee, the narration
    and the other account (offset_account_name) Zoho booked each one to;
  * expenses paid from a bank account (GET /expenses, newest first): expense account, vendor, description.
An expense categorized from a bank line shows up in both; the two are joined on the transaction id.

Nothing here is hard-coded per client: a payee is recognised by its UPI ID, its name read from the narration or the
vendor on the expense, and the account is looked up in the company's own chart of accounts.

Salaries: a payment is a salary when the account it was booked to before is one of the company's salary accounts
(Admin › Banking settings; by default accounts named like salary, wages, payroll, stipend, staff advance).
"""

from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banking.narration import NOISE, VPA, party_key, read_narration
from app.models import BankHistory, DepositAccount, LedgerAccount, Org

DEFAULT_MONTHS = 12
REFRESH_DAYS = 7
MAX_PAGES = 50  # 10,000 rows per bank account / expenses per read
SALARY_NAMES = re.compile(r"SALAR|WAGES|PAYROLL|STIPEND|STAFF ADVANCE|ADVANCE TO STAFF|EMPLOYEE ADVANCE|ADVANCE TO EMPLOYEE", re.I)

# Zoho transaction_type -> the app's category (None: not learned, e.g. payments that settle invoices or bills)
TYPES = {
    "expense": "expense",
    "owner_drawings": "owner_drawings",
    "owner_contribution": "owner_contribution",
    "other_income": "other_income",
    "interest_income": "other_income",
    "deposit": "transfer_in",
    "card_payment": "transfer_out",
    "journal": "journal",
    "manual_journal": "journal",
}
SKIP_STATUS = {"uncategorized", "excluded", "manually_added_excluded"}


def settings(org: Org) -> dict:
    return dict(org.banking_settings or {})


def months(org: Org) -> int:
    try:
        return max(1, min(36, int(settings(org).get("history_months") or DEFAULT_MONTHS)))
    except (TypeError, ValueError):
        return DEFAULT_MONTHS


def salary_account_ids(db: Session, org: Org, accounts: list | None = None) -> set[int]:
    """The accounts a salary is booked to: the company's choice in Admin, else accounts named like salary/wages/payroll."""
    chosen = settings(org).get("salary_account_ids")
    if chosen is not None:
        return {int(x) for x in chosen}
    accounts = accounts if accounts is not None else db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == org.id)).all()
    return {a.id for a in accounts if a.is_active and SALARY_NAMES.search(a.name or "")}


def needs_read(org: Org, today: date | None = None) -> bool:
    st = settings(org)
    today = today or date.today()
    if not st.get("history_read_at") or st.get("history_partial"):
        return True
    read = datetime.fromisoformat(st["history_read_at"]).date()
    want_from = today - timedelta(days=months(org) * 31)
    have_from = date.fromisoformat(st["history_from"]) if st.get("history_from") else today
    return (today - read).days >= REFRESH_DAYS or have_from > want_from


def _d(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _amt(v) -> Decimal:
    try:
        return abs(Decimal(str(v or 0)))
    except Exception:  # noqa: BLE001
        return Decimal(0)


class OutOfCalls(Exception):
    pass


def read(db: Session, org: Org, z, progress=lambda p, m: None, force: bool = False, budget: int | None = None) -> dict:
    """Read Zoho's history for the org into bank_history. Incremental: from a week before the last read, unless forced
    or the period asked for reaches further back than what was read. Stops (partial) when the run's Zoho calls run out."""
    from app.zoho import usage
    from app.zoho.sync import is_deposit

    today = date.today()
    st = settings(org)
    want_from = today - timedelta(days=months(org) * 31)
    start = want_from
    have_from = _d(st.get("history_from"))
    if not force and st.get("history_read_at") and not st.get("history_partial") and have_from and have_from <= want_from:
        start = max(want_from, datetime.fromisoformat(st["history_read_at"]).date() - timedelta(days=REFRESH_DAYS))
    budget = budget if budget is not None else usage.run_budget(org)
    calls0 = z.calls
    banks = [b for b in db.scalars(select(DepositAccount).where(DepositAccount.org_id == org.id, DepositAccount.is_active)) if b.external_account_id]
    bank_ids = {b.external_account_id for b in banks}
    have = {(h.source, h.external_id): h for h in db.scalars(select(BankHistory).where(BankHistory.org_id == org.id, BankHistory.date >= start))}
    added = updated = 0
    partial = None

    def pages(path: str, key: str, **params):
        for page in range(1, MAX_PAGES + 1):
            if z.calls - calls0 >= budget:
                raise OutOfCalls(f"stopped after {z.calls - calls0} Zoho calls (this run's allowance); press Read Zoho history again to carry on")
            d = z.get(path, page=page, per_page=200, sort_column="date", sort_order="D", **params)
            rows = d.get(key) or []
            yield from rows
            last = _d(rows[-1].get("date")) if rows else None
            if not (d.get("page_context") or {}).get("has_more_page") or (last and last < start):
                return

    def put(source: str, ext: str, **kw):
        nonlocal added, updated
        h = have.get((source, ext))
        if h is None:
            h = BankHistory(firm_id=org.firm_id, org_id=org.id, source=source, external_id=ext)
            db.add(h)
            have[(source, ext)] = h
            added += 1
        else:
            updated += 1
        for k, v in kw.items():
            setattr(h, k, v)

    try:
        for k, b in enumerate(banks):
            progress(5 + int(20 * k / max(1, len(banks))), f"Reading what Zoho booked before from {b.name}")
            for t in pages("/banktransactions", "banktransactions", account_id=b.external_account_id, filter_by="Status.All"):
                when = _d(t.get("date"))
                if not when or when < start or when > today:
                    continue
                status = str(t.get("status") or "").lower()
                ttype = str(t.get("transaction_type") or "").lower()
                if status in SKIP_STATUS or not t.get("transaction_id"):
                    continue
                inward = is_deposit(t)
                cat = TYPES.get(ttype)
                if ttype in ("transfer_fund", "transfer"):
                    cat = "transfer_in" if inward else "transfer_out"
                text = " ".join(filter(None, [t.get("description"), t.get("payee"), t.get("reference_number")]))
                n = read_narration(text)
                put("bank_txn", str(t["transaction_id"]), date=when, amount=_amt(t.get("amount")), direction="CR" if inward else "DR",
                    text=text[:2000] or None, party_key=(party_key(n.party or t.get("payee")) or None), party_ref=_vpa(n.party_ref),
                    txn_type=ttype or None, category=cat, account_name=t.get("offset_account_name") or None,
                    contact=t.get("payee") or t.get("customer_name") or t.get("vendor_name") or None, bank_external_id=b.external_account_id)
        progress(27, "Reading expenses paid from the bank accounts")
        for e in pages("/expenses", "expenses"):
            when = _d(e.get("date"))
            if not when or when < start or when > today or str(e.get("paid_through_account_id") or "") not in bank_ids:
                continue
            text = " ".join(filter(None, [e.get("description"), e.get("reference_number")]))
            n = read_narration(text)
            vendor = e.get("vendor_name") or None
            put("expense", str(e.get("expense_id")), date=when, amount=_amt(e.get("total") or e.get("amount")), direction="DR",
                text=text[:2000] or None, party_key=(party_key(vendor) or party_key(n.party) or None), party_ref=_vpa(n.party_ref),
                txn_type="expense", category="expense", account_name=e.get("account_name") or None, contact=vendor,
                bank_external_id=str(e.get("paid_through_account_id")))
    except OutOfCalls as e:
        partial = str(e)
    except Exception as e:  # noqa: BLE001 - Zoho refused or stopped answering: keep what was read, the session goes on
        partial = f"Zoho stopped the read ({e}); press Read Zoho history again to carry on"
    db.flush()
    st.update({"history_partial": bool(partial), "history_note": partial})
    if not partial:
        st["history_read_at"] = datetime.now(timezone.utc).isoformat()
        st["history_from"] = min(start, have_from).isoformat() if have_from else start.isoformat()
    org.banking_settings = st
    usage.save(org)
    return {"added": added, "updated": updated, "from": start.isoformat(), "partial": partial, "calls": z.calls - calls0}


def _vpa(ref: str | None) -> str | None:
    return ref.lower() if ref and VPA.match(ref) else None


def signature(text: str | None) -> str | None:
    """The words of a narration without numbers, references and bank noise: "NACH DR TATA CAPITAL EMI 12345" -> "TATA CAPITAL EMI"."""
    words = []
    for w in re.split(r"[^A-Za-z]+", (text or "").upper()):
        if len(w) >= 3 and w not in NOISE and not re.fullmatch(r"(HDFC|ICIC|SBIN|UTIB|KKBK|YESB|PUNB|BARB|IDFB|INDB)\w*", w):
            words.append(w)
    return " ".join(words[:4]) or None


# ---- using the history ------------------------------------------------------------------
@dataclass
class Entry:
    category: str
    account_id: int
    contact: str | None
    amount: Decimal
    date: date | None
    direction: str
    key: str  # party key / UPI ID / signature it was filed under (for the salary month check)


@dataclass
class Found:
    category: str
    account_id: int
    contact: str | None
    n: int
    total: int
    usual: Decimal
    last: date | None
    via: str  # ref | party | sig
    who: str
    amounts: list = field(default_factory=list)
    dates: list = field(default_factory=list)


class Index:
    """History filed by UPI ID, party name and narration words, for a quick look-up per bank line."""

    def __init__(self, rows: list[BankHistory], accounts: list[LedgerAccount]):
        by_name = {(a.name or "").strip().lower(): a for a in accounts}
        self.size = 0
        self.keys: dict[tuple[str, str], list[Entry]] = defaultdict(list)
        seen: dict[str, BankHistory] = {}
        for h in rows:  # an expense categorized from a bank line appears twice: keep the one that knows the account
            prev = seen.get(h.external_id)
            if prev is None or (not prev.account_name and h.account_name):
                seen[h.external_id] = h
        for h in seen.values():
            acc = by_name.get((h.account_name or "").strip().lower())
            if not h.category or acc is None:
                continue
            self.size += 1
            for via, k in (("ref", h.party_ref), ("party", h.party_key), ("sig", signature(h.text))):
                if k and (via != "party" or len(k) >= 3):
                    self.keys[(via, k)].append(Entry(h.category, acc.id, h.contact, h.amount, h.date, h.direction, k))

    def lookup(self, line, allowed_dirs: dict) -> Found | None:
        n = read_narration(line.narration)
        tries = [("ref", _vpa(line.party_ref) or _vpa(n.party_ref)), ("party", party_key(line.party)), ("sig", signature(line.narration))]
        for via, k in tries:
            if not k:
                continue
            es = [e for e in self.keys.get((via, k), []) if e.direction == line.direction and allowed_dirs.get(e.category) in ("ANY", line.direction)]
            if not es:
                continue
            groups = Counter((e.category, e.account_id) for e in es)
            (cat, acc), cnt = groups.most_common(1)[0]
            top = [e for e in es if (e.category, e.account_id) == (cat, acc)]
            contacts = Counter(e.contact for e in top if e.contact)
            amounts = [e.amount for e in top]
            return Found(cat, acc, contacts.most_common(1)[0][0] if contacts else None, cnt, len(es),
                         Decimal(str(statistics.median(amounts))).quantize(Decimal("1.00")), max((e.date for e in top if e.date), default=None),
                         via, k if via != "sig" else (line.party or k), amounts, [e.date for e in top if e.date])
        return None


def load_index(db: Session, org_id: int, accounts: list) -> Index:
    rows = db.scalars(select(BankHistory).where(BankHistory.org_id == org_id)).all()
    return Index(list(rows), accounts)
