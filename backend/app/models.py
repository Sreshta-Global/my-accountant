"""Data model.

Tenancy has three levels: firm (a CA firm using My Accountant), client (that
firm's customer) and org (a Zoho or Tally company of that client). Every tenant
table carries firm_id, and client-level tables also carry client_id, so row-level
security and permission checks can be enforced on every row.
"""

import datetime as dt
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


MODULES = ("reco", "banking", "bills", "compliance", "statements", "admin")
ACTIONS = ("view", "prepare", "approve", "post")


class Firm(Base):
    __tablename__ = "firms"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    logo_url: Mapped[str | None] = mapped_column(Text)
    primary_color: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    # Null firm_id = platform admin (Sreshta's own team, across all firms).
    firm_id: Mapped[int | None] = mapped_column(ForeignKey("firms.id"))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(30), default="member")  # platform_admin | firm_admin | member
    totp_secret: Mapped[str | None] = mapped_column(String(64))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    firm: Mapped[Firm | None] = relationship()


class Client(Base):
    __tablename__ = "clients"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    gstin: Mapped[str | None] = mapped_column(String(20))
    pan: Mapped[str | None] = mapped_column(String(12))
    state: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    orgs: Mapped[list["Org"]] = relationship(back_populates="client", order_by="Org.id")


class Org(Base):
    __tablename__ = "orgs"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    provider: Mapped[str] = mapped_column(String(20), default="zoho")  # zoho | tally
    external_org_id: Mapped[str | None] = mapped_column(String(64))
    fy_start_month: Mapped[int] = mapped_column(Integer, default=4)

    client: Mapped[Client] = relationship(back_populates="orgs")


class DepositAccount(Base):
    """A Zoho account payments may be deposited to (e.g. "Paytm - TBDS"), listed per org.

    Reco sessions must pick one of these; free text is not accepted, so a misspelt
    name can never send payments to the wrong ledger.
    """

    __tablename__ = "deposit_accounts"
    __table_args__ = (UniqueConstraint("org_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    # Statement layout this account is proposed for by default.
    default_profile_id: Mapped[int | None] = mapped_column(ForeignKey("source_profiles.id"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # Filled when the account comes from Zoho's Chart of Accounts export (or, later, the API).
    account_type: Mapped[str | None] = mapped_column(String(60))
    external_account_id: Mapped[str | None] = mapped_column(String(60))


class Grant(Base):
    """user x client x module x action. Firm admins implicitly hold every grant in their firm."""

    __tablename__ = "grants"
    __table_args__ = (UniqueConstraint("user_id", "client_id", "module", "action"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    module: Mapped[str] = mapped_column(String(30))
    action: Mapped[str] = mapped_column(String(20))


class AuditEvent(Base):
    """Append-only. The app role has INSERT and SELECT only on this table (see migration)."""

    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_firm_at", "firm_id", "at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int | None] = mapped_column(ForeignKey("firms.id"))
    client_id: Mapped[int | None] = mapped_column(Integer)
    org_id: Mapped[int | None] = mapped_column(Integer)
    user_id: Mapped[int | None] = mapped_column(Integer)
    user_email: Mapped[str | None] = mapped_column(String(254))
    action: Mapped[str] = mapped_column(String(80))
    entity_type: Mapped[str] = mapped_column(String(60))
    entity_id: Mapped[str | None] = mapped_column(String(60))
    before: Mapped[dict | None] = mapped_column(JSON)
    after: Mapped[dict | None] = mapped_column(JSON)
    ip: Mapped[str | None] = mapped_column(String(64))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SourceProfile(Base):
    """How one kind of statement maps onto the common schema.

    firm_id null = built-in profile shared by every firm (read-only for them).
    """

    __tablename__ = "source_profiles"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int | None] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("clients.id"))
    key: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(30))  # ledger | statement | zoho_invoices
    config: Mapped[dict] = mapped_column(JSON)


class RuleSet(Base):
    __tablename__ = "rule_sets"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int | None] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("clients.id"))
    key: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(200))
    config: Mapped[dict] = mapped_column(JSON)


class Upload(Base):
    __tablename__ = "uploads"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    filename: Mapped[str] = mapped_column(String(300))
    storage_key: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    scan_status: Mapped[str] = mapped_column(String(20), default="not_scanned")
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("clients.id"))
    type: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued | running | done | failed
    progress: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict | None] = mapped_column(JSON)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RecoSession(Base):
    __tablename__ = "reco_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"))
    name: Mapped[str] = mapped_column(String(200))
    # Left = what should be settled (invoice legs). Right = money received (statement lines).
    left_upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"))
    left_profile_id: Mapped[int] = mapped_column(ForeignKey("source_profiles.id"))
    right_upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"))
    right_profile_id: Mapped[int] = mapped_column(ForeignKey("source_profiles.id"))
    zoho_upload_id: Mapped[int | None] = mapped_column(ForeignKey("uploads.id"))
    zoho_profile_id: Mapped[int | None] = mapped_column(ForeignKey("source_profiles.id"))
    ruleset_id: Mapped[int] = mapped_column(ForeignKey("rule_sets.id"))
    rules_snapshot: Mapped[dict | None] = mapped_column(JSON)
    # A = billing sheet with collected amounts per mode; B = open invoices carrying the payment reference.
    input_type: Mapped[str] = mapped_column(String(1), default="A", server_default="A")
    deposit_account_id: Mapped[int | None] = mapped_column(ForeignKey("deposit_accounts.id"))
    deposit_to: Mapped[str | None] = mapped_column(String(200))  # name snapshot of the Zoho "Deposit To" account
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | running | ready | failed
    stats: Mapped[dict | None] = mapped_column(JSON)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"))
    locked_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Record(Base):
    """One normalized line from an uploaded file, in the common schema."""

    __tablename__ = "records"
    __table_args__ = (Index("ix_records_session_side", "session_id", "side"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"))
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    session_id: Mapped[int] = mapped_column(ForeignKey("reco_sessions.id", ondelete="CASCADE"))
    side: Mapped[str] = mapped_column(String(1))  # L | R
    row_no: Mapped[int] = mapped_column(Integer)
    date: Mapped[dt.date | None] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    reference: Mapped[str | None] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    counterparty: Mapped[str | None] = mapped_column(String(200))
    mode: Mapped[str | None] = mapped_column(String(40))
    # Set when the record is not eligible for matching (e.g. invoice already paid in Zoho).
    excluded_reason: Mapped[str | None] = mapped_column(Text)
    # Zoho enrichment for invoice legs: the Zoho invoice actually to pay, its balance, notes.
    # Payment reference recorded on the invoice side (UPI transaction ID, card last digits, UTR).
    payment_ref: Mapped[str | None] = mapped_column(String(120))
    target_reference: Mapped[str | None] = mapped_column(String(120))
    target_customer: Mapped[str | None] = mapped_column(String(200))
    target_balance: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    target_note: Mapped[str | None] = mapped_column(Text)
    raw: Mapped[dict | None] = mapped_column(JSON)


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (Index("ix_matches_session_status", "session_id", "status"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"))
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    session_id: Mapped[int] = mapped_column(ForeignKey("reco_sessions.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))  # one_to_one | split | combined | manual
    pass_name: Mapped[str] = mapped_column(String(40))
    score: Mapped[int] = mapped_column(Integer)
    confidence: Mapped[str] = mapped_column(String(10))  # high | medium | low
    reason: Mapped[str] = mapped_column(Text)
    difference: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    status: Mapped[str] = mapped_column(String(20), default="proposed")  # proposed | accepted | rejected
    note: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    export_batch_id: Mapped[int | None] = mapped_column(ForeignKey("export_batches.id"))

    items: Mapped[list["MatchItem"]] = relationship(
        back_populates="match", cascade="all, delete-orphan", order_by="MatchItem.id"
    )


class MatchItem(Base):
    __tablename__ = "match_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"))
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id", ondelete="CASCADE"), index=True)
    record_id: Mapped[int] = mapped_column(ForeignKey("records.id", ondelete="CASCADE"), index=True)
    side: Mapped[str] = mapped_column(String(1))

    match: Mapped[Match] = relationship(back_populates="items")
    record: Mapped[Record] = relationship()


class ExportBatch(Base):
    __tablename__ = "export_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"))
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    session_id: Mapped[int] = mapped_column(ForeignKey("reco_sessions.id", ondelete="CASCADE"))
    format: Mapped[str] = mapped_column(String(20))
    storage_key: Mapped[str] = mapped_column(String(300))
    rows: Mapped[int] = mapped_column(Integer)
    total: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LedgerAccount(Base):
    """An org's chart of accounts, from Zoho's Chart of Accounts export (later the API).

    Bills pick their expense account from here, never from free text."""

    __tablename__ = "ledger_accounts"
    __table_args__ = (UniqueConstraint("org_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    account_type: Mapped[str | None] = mapped_column(String(60))
    code: Mapped[str | None] = mapped_column(String(60))
    external_account_id: Mapped[str | None] = mapped_column(String(60))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


# ---- GST: GSTR-2B vs purchase register ------------------------------------------
class GstSession(Base):
    __tablename__ = "gst_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"))
    name: Mapped[str] = mapped_column(String(200))
    period: Mapped[str | None] = mapped_column(String(7))  # YYYY-MM of the GSTR-2B
    twob_upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"))
    # [{"upload_id": .., "profile_id": ..}] - bills export, vendor credits, or any purchase register
    books: Mapped[list] = mapped_column(JSON)
    rules: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | ready | failed
    stats: Mapped[dict | None] = mapped_column(JSON)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"))
    locked_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GstDoc(Base):
    """One invoice or credit/debit note, from the GSTR-2B ("2B") or the books ("PR"), with rate lines folded in."""

    __tablename__ = "gst_docs"
    __table_args__ = (Index("ix_gst_docs_session_side", "session_id", "side"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"))
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    session_id: Mapped[int] = mapped_column(ForeignKey("gst_sessions.id", ondelete="CASCADE"))
    side: Mapped[str] = mapped_column(String(2))  # 2B | PR
    doc_type: Mapped[str] = mapped_column(String(3))  # INV | CN | DN
    gstin: Mapped[str | None] = mapped_column(String(15))
    party: Mapped[str | None] = mapped_column(String(200))
    doc_no: Mapped[str] = mapped_column(String(60))
    date: Mapped[dt.date | None] = mapped_column(Date)
    taxable: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    igst: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    cgst: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    sgst: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    cess: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    pos: Mapped[str | None] = mapped_column(String(60))
    reverse_charge: Mapped[bool] = mapped_column(Boolean, default=False)
    itc_available: Mapped[str | None] = mapped_column(String(20))
    filing_period: Mapped[str | None] = mapped_column(String(20))
    source: Mapped[str | None] = mapped_column(String(60))  # sheet or file it came from
    lines: Mapped[list | None] = mapped_column(JSON)  # rate-wise lines; for books also account / HSN
    bill_id: Mapped[int | None] = mapped_column(ForeignKey("bills.id"))


class GstMatch(Base):
    __tablename__ = "gst_matches"
    __table_args__ = (Index("ix_gst_matches_session", "session_id", "status"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"))
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    session_id: Mapped[int] = mapped_column(ForeignKey("gst_sessions.id", ondelete="CASCADE"))
    twob_id: Mapped[int] = mapped_column(ForeignKey("gst_docs.id", ondelete="CASCADE"), index=True)
    pr_id: Mapped[int] = mapped_column(ForeignKey("gst_docs.id", ondelete="CASCADE"), index=True)
    pass_name: Mapped[str] = mapped_column(String(30))
    confidence: Mapped[str] = mapped_column(String(10))  # high | medium
    bucket: Mapped[str] = mapped_column(String(20))  # matched | differences
    reason: Mapped[str] = mapped_column(Text)
    differences: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="proposed")  # proposed | accepted | rejected
    note: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---- Bills -------------------------------------------------------------------------
class Bill(Base):
    """A purchase bill to be accounted in Zoho. Comes from GSTR-2B today; uploads and OCR later."""

    __tablename__ = "bills"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"))
    source: Mapped[str] = mapped_column(String(20))  # gstr2b | upload | ocr
    source_ref: Mapped[str | None] = mapped_column(String(120))
    doc_type: Mapped[str] = mapped_column(String(3), default="INV")  # INV -> bill, CN -> vendor credit
    vendor_gstin: Mapped[str | None] = mapped_column(String(15))
    vendor_name: Mapped[str | None] = mapped_column(String(200))
    supplier_name: Mapped[str | None] = mapped_column(String(200))  # as on the GST return / bill
    new_vendor: Mapped[bool] = mapped_column(Boolean, default=False)
    bill_no: Mapped[str] = mapped_column(String(60))
    bill_date: Mapped[dt.date | None] = mapped_column(Date)
    due_date: Mapped[dt.date | None] = mapped_column(Date)
    place_of_supply: Mapped[str | None] = mapped_column(String(60))
    reverse_charge: Mapped[bool] = mapped_column(Boolean, default=False)
    itc_eligibility: Mapped[str] = mapped_column(String(30), default="eligible")
    lines: Mapped[list] = mapped_column(JSON)  # [{rate, taxable, igst, cgst, sgst, cess, hsn, description}]
    taxable: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    tax: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    total: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("ledger_accounts.id"))
    account_hint: Mapped[str | None] = mapped_column(Text)  # why this account was proposed
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | approved | exported | discarded
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    export_id: Mapped[int | None] = mapped_column(ForeignKey("bill_exports.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BillExport(Base):
    __tablename__ = "bill_exports"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"))
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"))
    format: Mapped[str] = mapped_column(String(20))
    storage_key: Mapped[str] = mapped_column(String(300))
    rows: Mapped[int] = mapped_column(Integer)
    total: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class VendorMap(Base):
    """What was learned about a supplier: its Zoho vendor name and usual expense account."""

    __tablename__ = "vendor_maps"
    __table_args__ = (UniqueConstraint("org_id", "gstin"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    gstin: Mapped[str] = mapped_column(String(15))
    vendor_name: Mapped[str] = mapped_column(String(200))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("ledger_accounts.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# Tables protected by row-level security on firm_id (see the initial migration).
RLS_TABLES = (
    "clients",
    "orgs",
    "grants",
    "audit_events",
    "uploads",
    "jobs",
    "reco_sessions",
    "records",
    "matches",
    "match_items",
    "export_batches",
    "deposit_accounts",
    "ledger_accounts",
    "gst_sessions",
    "gst_docs",
    "gst_matches",
    "bills",
    "bill_exports",
    "vendor_maps",
)
# Built-in rows (firm_id null) are readable by every firm.
RLS_SHARED_TABLES = ("source_profiles", "rule_sets")
