"""Read masters and open documents from Zoho Books into the app (nothing is written to Zoho here).

  chart of accounts  -> ledger accounts (Banking and Bills pick from these)
  bank accounts      -> Deposit To / Paid Through list (bank and credit card accounts are added;
                        cash and clearing accounts stay the admin's choice, now with their Zoho ids)
  vendors            -> vendor list for Bills (with each vendor's default TDS)
  TDS rates          -> the TDS a bill can carry (Settings > Taxes > TDS); none if TDS is off in Zoho
  uncategorized bank lines, open invoices, open bills -> a banking session
"""

from __future__ import annotations

import re

from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ingest.vendors import clean_gstin
from app.models import BankLine, BankOpenItem, BankSession, DepositAccount, LedgerAccount, Org, TdsTax, Vendor
from app.zoho.client import MAX_PAGES, TooManyRows, ZohoClient, ZohoError


def nice_type(t: str | None) -> str | None:
    """'other_current_asset' -> 'Other Current Asset' (as in Zoho's export)."""
    return " ".join(w.capitalize() for w in (t or "").replace("_", " ").split()) or None


def _d(s: str | None) -> date | None:
    try:
        return date.fromisoformat((s or "")[:10])
    except ValueError:
        return None


def _amt(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"))


def sync_accounts(db: Session, org: Org, z: ZohoClient) -> dict:
    rows = z.get_all("/chartofaccounts", "chartofaccounts")
    have = {a.external_account_id: a for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == org.id)) if a.external_account_id}
    by_name = {a.name: a for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == org.id))}
    added = updated = 0
    seen = set()
    for r in rows:
        ext, name = str(r.get("account_id")), (r.get("account_name") or "").strip()
        if not name or ext in seen:
            continue
        seen.add(ext)
        a = have.get(ext) or by_name.get(name)
        if a is None:
            a = LedgerAccount(firm_id=org.firm_id, org_id=org.id, name=name)
            db.add(a)
            by_name[name] = a
            added += 1
        else:
            updated += 1
        a.name, a.external_account_id = name, ext
        a.account_type, a.code = nice_type(r.get("account_type")), r.get("account_code") or None
        a.parent, a.is_active = r.get("parent_account_name") or None, bool(r.get("is_active", True))
    gone = 0
    for a in by_name.values():
        if a.external_account_id and a.external_account_id not in seen and a.is_active:
            a.is_active, gone = False, gone + 1
    # Deposit To accounts already listed get their Zoho id, matched by name
    deps = db.scalars(select(DepositAccount).where(DepositAccount.org_id == org.id)).all()
    ids = {(r.get("account_name") or "").strip(): str(r.get("account_id")) for r in rows}
    for d in deps:
        if d.name in ids:
            d.external_account_id = ids[d.name]
    db.flush()
    return {"accounts": len(seen), "added": added, "updated": updated, "deactivated": gone}


def clean_pan(v) -> str | None:
    """A PAN as Zoho holds it, if it is one: anything else typed into the field (longer text, a GSTIN) is left out."""
    t = re.sub(r"[^A-Za-z0-9]", "", str(v or "")).upper()
    if len(t) == 15 and re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z]\w{3}", t):
        t = t[2:12]  # a GSTIN typed as the PAN
    return t if re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", t) else None


def sync_bank_accounts(db: Session, org: Org, z: ZohoClient) -> dict:
    rows = z.get_all("/bankaccounts", "bankaccounts")
    deps = db.scalars(select(DepositAccount).where(DepositAccount.org_id == org.id)).all()
    by_ext = {d.external_account_id: d for d in deps if d.external_account_id}
    by_name = {d.name: d for d in deps}
    added = 0
    out = []
    for r in rows:
        ext, name = str(r.get("account_id")), (r.get("account_name") or "").strip()
        d = by_ext.get(ext) or by_name.get(name)
        if d is None:
            d = DepositAccount(firm_id=org.firm_id, org_id=org.id, name=name)
            db.add(d)
            added += 1
        d.name, d.external_account_id = name, ext
        d.account_type = nice_type(r.get("account_type")) or "Bank"
        d.is_active = bool(r.get("is_active", True))
        out.append({"name": name, "uncategorized": r.get("uncategorized_transactions"), "balance": r.get("balance")})
    db.flush()
    return {"bank_accounts": len(rows), "added": added, "list": out}


def sync_vendors(db: Session, org: Org, z: ZohoClient) -> dict:
    rows = z.get_all("/contacts", "contacts", contact_type="vendor")
    have = list(db.scalars(select(Vendor).where(Vendor.org_id == org.id)))
    by_ext = {v.external_contact_id: v for v in have if v.external_contact_id}
    by_name = {v.name: v for v in have}
    added = 0
    seen = set()
    for r in rows:
        ext, name = str(r.get("contact_id")), (r.get("contact_name") or "").strip()
        if not name:
            continue
        seen.add(ext)
        v = by_ext.get(ext) or by_name.get(name)
        if v is None:
            v = Vendor(firm_id=org.firm_id, org_id=org.id, name=name)
            db.add(v)
            by_name[name] = v
            added += 1
        gstin = clean_gstin(r.get("gst_no"))
        v.name, v.external_contact_id, v.company_name = name, ext, r.get("company_name") or None
        v.gstin, v.pan = gstin, clean_pan(r.get("pan_no")) or (gstin[2:12] if gstin else None)
        v.gst_treatment, v.place = r.get("gst_treatment") or None, r.get("place_of_contact") or None
        v.is_active = (r.get("status") or "active") == "active"
        if "tds_tax_id" in r:
            v.tds_external_id = str(r.get("tds_tax_id") or "") or None
    gone = 0
    for v in by_name.values():
        if v.external_contact_id and v.external_contact_id not in seen and v.is_active:
            v.is_active, gone = False, gone + 1
    db.flush()
    return {"vendors": len(seen), "added": added, "deactivated": gone, "with_gstin": sum(1 for r in rows if clean_gstin(r.get("gst_no")))}


def sync_customers(db: Session, org: Org, z: ZohoClient) -> dict:
    from app.models import Customer

    try:
        rows = z.get_all("/contacts", "contacts", contact_type="customer")
    except TooManyRows:
        # A retail / POS org can have tens of thousands of walk-in customers. Keep what is already here and let the
        # rest of the sync (accounts, bank accounts, vendors, TDS) finish instead of failing it all.
        return {"customers": db.scalar(select(func.count()).select_from(Customer).where(Customer.org_id == org.id)) or 0,
                "added": 0, "deactivated": 0, "with_gstin": 0, "skipped": True,
                "note": f"More than {MAX_PAGES * 200:,} customers in Zoho; the customer list was not read"}
    have = list(db.scalars(select(Customer).where(Customer.org_id == org.id)))
    by_ext = {c.external_contact_id: c for c in have if c.external_contact_id}
    by_name = {c.name: c for c in have}
    added = 0
    seen = set()
    for r in rows:
        ext, name = str(r.get("contact_id")), (r.get("contact_name") or "").strip()
        if not name:
            continue
        seen.add(ext)
        c = by_ext.get(ext) or by_name.get(name)
        if c is None:
            c = Customer(firm_id=org.firm_id, org_id=org.id, name=name)
            db.add(c)
            by_name[name] = c
            added += 1
        gstin = clean_gstin(r.get("gst_no"))
        c.name, c.external_contact_id, c.company_name = name, ext, r.get("company_name") or None
        c.gstin, c.pan = gstin, clean_pan(r.get("pan_no")) or (gstin[2:12] if gstin else None)
        c.gst_treatment, c.place = r.get("gst_treatment") or None, r.get("place_of_contact") or None
        c.is_active = (r.get("status") or "active") == "active"
    gone = 0
    for c in by_name.values():
        if c.external_contact_id and c.external_contact_id not in seen and c.is_active:
            c.is_active, gone = False, gone + 1
    db.flush()
    return {"customers": len(seen), "added": added, "deactivated": gone, "with_gstin": sum(1 for r in rows if clean_gstin(r.get("gst_no")))}


def sync_tds(db: Session, org: Org, z: ZohoClient) -> dict:
    """The org's TDS rates (Zoho lists them under taxes with is_tds_request=true). Rates Zoho no longer has are marked inactive."""
    try:
        rows = z.get_all("/settings/taxes", "taxes", is_tds_request="true")
    except ZohoError as e:  # TDS not enabled in this org
        return {"tds": 0, "note": str(e)[:200]}
    rows = [r for r in rows if "tds" in str(r.get("tax_type") or "").lower() and r.get("tax_id")]
    have = {t.external_id: t for t in db.scalars(select(TdsTax).where(TdsTax.org_id == org.id))}
    seen = set()
    for r in rows:
        ext = str(r["tax_id"])
        seen.add(ext)
        t = have.get(ext)
        if t is None:
            t = TdsTax(firm_id=org.firm_id, org_id=org.id, external_id=ext, name="", rate=Decimal(0))
            db.add(t)
            have[ext] = t
        t.name = (r.get("tax_name") or "").strip()[:200] or ext
        try:
            t.rate = Decimal(str(r.get("tax_percentage") or 0))
        except Exception:  # noqa: BLE001
            t.rate = Decimal(0)
        t.section = (r.get("tax_specific_type") or None)
        t.is_active = not r.get("is_inactive") and str(r.get("status") or "active").lower() != "inactive"
    for ext, t in have.items():
        if ext not in seen:
            t.is_active = False
    db.flush()
    return {"tds": len(seen)}


def _loc_gstin(r: dict) -> str | None:
    """The GSTIN a Zoho location carries, under whichever name Zoho uses for it."""
    from app.sales.eco_read import gstin_of

    for k in ("gst_no", "gstin", "tax_reg_no", "tax_registration_no", "gst_number"):
        g = gstin_of(r.get(k))
        if g:
            return g
    for v in r.values():  # nested tax settings
        if isinstance(v, dict):
            g = _loc_gstin(v)
            if g:
                return g
    return None


def sync_locations(db: Session, org: Org, z: ZohoClient) -> dict:
    """Zoho Locations (a company with a GST registration in more than one state keeps one per GSTIN). Read only.
    An org without locations switched on answers with an error: that is not a failure of the sync."""
    from app.zoho.client import ZohoError

    try:
        rows = z.get_all("/locations", "locations")
    except ZohoError:
        return {"locations": 0}
    out = []
    for r in rows:
        if r.get("location_id") is None or str(r.get("status") or "active").lower() not in ("active", ""):
            continue
        g = _loc_gstin(r)
        if g is None:
            try:  # the list may leave the GSTIN out; the location's own record has it
                g = _loc_gstin(z.get(f"/locations/{r['location_id']}").get("location") or {})
            except ZohoError:
                g = None
        out.append({"location_id": str(r["location_id"]), "name": r.get("location_name") or r.get("name") or "",
                    "is_primary": bool(r.get("is_primary")), "gstin": g, "type": r.get("type")})
    org.locations = out
    m = dict(org.gst_locations or {})
    ids = {x["location_id"] for x in out}
    m = {g: lid for g, lid in m.items() if lid in ids}  # a location removed in Zoho
    for x in out:
        if x["gstin"] and x["gstin"] not in m:
            m[x["gstin"]] = x["location_id"]
    org.gst_locations = m
    db.flush()
    return {"locations": len(out), "with_gstin": sum(1 for x in out if x["gstin"])}


def sync_all(db: Session, org: Org, z: ZohoClient, conn) -> dict:
    out = {"accounts": sync_accounts(db, org, z), "bank_accounts": sync_bank_accounts(db, org, z), "vendors": sync_vendors(db, org, z),
           "customers": sync_customers(db, org, z), "tds": sync_tds(db, org, z), "locations": sync_locations(db, org, z)}
    conn.last_sync = {"at": datetime.now(timezone.utc).isoformat(), **{k: {kk: vv for kk, vv in v.items() if kk != "list"} for k, v in out.items()}}
    return out


# ---- banking session from Zoho ------------------------------------------------------
def _open_docs(z: ZohoClient, path: str, key: str, filters: list[str]) -> list[dict]:
    seen: dict[str, dict] = {}
    for f in filters:
        for r in z.get_all(path, key, filter_by=f):
            seen[str(r.get("invoice_id") or r.get("bill_id"))] = r
    return [r for r in seen.values() if _amt(r.get("balance")) > 0]


def is_deposit(t: dict) -> bool:
    """Money into the bank. Zoho books from the bank account's side: a deposit is a debit to the bank, a withdrawal a credit."""
    tt = str(t.get("transaction_type") or "").lower()
    if "deposit" in tt:
        return True
    if "withdraw" in tt:
        return False
    return str(t.get("debit_or_credit") or "").lower() == "debit"


def load_bank_session(db: Session, s: BankSession, z: ZohoClient, progress=lambda p, m: None) -> dict:
    """The uncategorized lines of the session's bank account (or of every bank account of the org, when the session has
    none), plus the org's open invoices and bills."""
    if s.bank_account_id:
        bank = db.get(DepositAccount, s.bank_account_id)
        if not bank or not bank.external_account_id:
            raise ZohoError("This bank account has no Zoho id yet; run Sync from Zoho in Admin")
        banks = [bank]
    else:
        deps = {d.external_account_id: d for d in db.scalars(select(DepositAccount).where(DepositAccount.org_id == s.org_id, DepositAccount.is_active))
                if d.external_account_id}
        live = z.get_all("/bankaccounts", "bankaccounts")
        banks = [deps[str(r.get("account_id"))] for r in live
                 if r.get("is_active", True) and str(r.get("account_id")) in deps and (r.get("uncategorized_transactions") is None or int(r.get("uncategorized_transactions") or 0) > 0)]
        if not deps:
            raise ZohoError("No bank accounts from Zoho yet; run Sync from Zoho in Admin")
    from app.banking.narration import read_narration

    lines = []
    per_bank = {}
    k = 0
    for b in banks:
        progress(10, f"Fetching uncategorized lines of {b.name} from Zoho")
        txs = z.get_all("/banktransactions", "banktransactions", account_id=b.external_account_id, filter_by="Status.Uncategorized")
        per_bank[b.name] = len(txs)
        for t in txs:
            k += 1
            amt = _amt(t.get("amount"))
            credit = is_deposit(t)
            text = " ".join(filter(None, [t.get("description"), t.get("payee")]))
            n = read_narration(text)
            lines.append(BankLine(firm_id=s.firm_id, client_id=s.client_id, session_id=s.id, row_no=k, date=_d(t.get("date")),
                                  amount=amt if credit else -amt, direction="CR" if credit else "DR", narration=text or None,
                                  reference=t.get("reference_number") or None, channel=n.channel, party=n.party or t.get("payee") or None,
                                  party_ref=n.party_ref, external_id=str(t.get("transaction_id")), bank_account_id=b.id))
    progress(25, "Fetching open invoices and bills from Zoho")
    items = []
    for k, r in enumerate(_open_docs(z, "/invoices", "invoices", ["Status.Unpaid", "Status.PartiallyPaid", "Status.OverDue"]), start=1):
        items.append(BankOpenItem(firm_id=s.firm_id, client_id=s.client_id, session_id=s.id, kind="INV", row_no=k, date=_d(r.get("date")),
                                  number=r.get("invoice_number"), party=r.get("customer_name"), amount=_amt(r.get("balance")),
                                  total=_amt(r.get("total")), external_id=str(r.get("invoice_id")), party_external_id=str(r.get("customer_id"))))
    for k, r in enumerate(_open_docs(z, "/bills", "bills", ["Status.Open", "Status.Overdue", "Status.PartiallyPaid"]), start=1):
        items.append(BankOpenItem(firm_id=s.firm_id, client_id=s.client_id, session_id=s.id, kind="BILL", row_no=k, date=_d(r.get("date")),
                                  number=r.get("bill_number"), party=r.get("vendor_name"), amount=_amt(r.get("balance")),
                                  total=_amt(r.get("total")), external_id=str(r.get("bill_id")), party_external_id=str(r.get("vendor_id"))))
    db.add_all(lines + items)
    db.flush()
    return {"lines": len(lines), "credits": sum(1 for l in lines if l.direction == "CR"), "debits": sum(1 for l in lines if l.direction == "DR"),
            "open_invoices": sum(1 for i in items if i.kind == "INV"), "open_bills": sum(1 for i in items if i.kind == "BILL"), "source": "zoho",
            "directions": 2, **({} if s.bank_account_id else {"accounts": per_bank})}  # 2: deposits read as Zoho debits (sessions without it had deposits and withdrawals swapped)
