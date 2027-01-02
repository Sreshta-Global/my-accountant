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
    CheckConstraint,
    JSON,
    BigInteger,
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
    or_,
)
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


MODULES = ("reco", "banking", "bills", "sales", "compliance", "statements", "fixed_assets", "payroll", "admin")
ACTIONS = ("view", "prepare", "approve", "post")


class Firm(Base):
    __tablename__ = "firms"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    logo_url: Mapped[str | None] = mapped_column(Text)
    primary_color: Mapped[str | None] = mapped_column(String(20))
    sister_name: Mapped[str | None] = mapped_column(String(200))  # a second firm shown beside this one on the login page
    sister_logo_url: Mapped[str | None] = mapped_column(Text)
    tds_rates: Mapped[list | None] = mapped_column(JSON)  # the firm's own TDS limits and rates, over app.audit.tds_rules.BUILTIN
    tracker_url: Mapped[str | None] = mapped_column(String(300))  # the firm's work tracker, opened from the menu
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
    designation: Mapped[str | None] = mapped_column(String(60))  # Partner, Manager, Accountant... shown in Messages; gives no access
    tracker_user_id: Mapped[int | None] = mapped_column(Integer)  # the same person's number in the work tracker (app.signin)
    tracker_login: Mapped[bool | None] = mapped_column(Boolean)  # true: signs in with the tracker; false: that was stopped and there is no other way in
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
    gst_unregistered: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # not registered under GST: no GSTIN, no ITC
    # nature of the entity (app.fs.catalog.ENTITY_TYPES); sets the format of its financial statements. Never guessed.
    entity_type: Mapped[str | None] = mapped_column(String(20))
    small_company: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # Sec 2(85): no cash flow needed
    fs_profile: Mapped[dict | None] = mapped_column(JSON)  # printed on the statements: id no., address, auditor, signatories
    # fixed asset register: {"book_method": "slm"|"wdv", "book_rates": [...], "it_rates": [...], "it_opening": {"from", "wdv"}}
    fa_settings: Mapped[dict | None] = mapped_column(JSON)
    tracker_details: Mapped[dict | None] = mapped_column(JSON)  # what the work tracker has of it (app.registration.known)
    logo_key: Mapped[str | None] = mapped_column(String(300))  # its logo, for its payslips and letters (app.core.logo)
    partner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # the reporting partner: may open all of this client's groups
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
    # Zoho Locations (one per GST registration where Zoho has several): [{"location_id", "name", "is_primary", "gstin"}], from Sync
    locations: Mapped[list | None] = mapped_column(JSON)
    gst_locations: Mapped[dict | None] = mapped_column(JSON)  # GSTIN -> Zoho location_id: documents of that GSTIN post there
    # Zoho API allowance: {"limit": calls a day on the org's Zoho plan or None, "day": "YYYY-MM-DD", "used": calls that day}
    zoho_calls: Mapped[dict | None] = mapped_column(JSON)
    # Banking: {"salary_account_ids": [...], "history_months": 12, "history_read_at": iso, "history_from": "YYYY-MM-DD", "history_partial": bool}
    banking_settings: Mapped[dict | None] = mapped_column(JSON)
    # Tally: the company's name in Tally as the connector reports it (mapped under Connect > Tally); last Sync from Tally
    tally_company: Mapped[str | None] = mapped_column(String(250))
    tally_sync: Mapped[dict | None] = mapped_column(JSON)
    tally_settings: Mapped[dict | None] = mapped_column(JSON)  # posting into Tally: voucher types and ledgers (app.tally.post)
    tds_settings: Mapped[dict | None] = mapped_column(JSON)  # TDS check: ledger -> section, parties, who deducts, locks (app.audit.tds_setup)

    client: Mapped[Client] = relationship(back_populates="orgs")


def own_books(c: Client) -> Org:
    """The place for a new client's books. Its files are worked on without Zoho or Tally; connecting one later uses the same place."""
    return Org(firm_id=c.firm_id, client_id=c.id, name=c.name, provider="zoho")  # "zoho" without a link = not connected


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
    # Optional: only invoices whose number matches this pattern settle into this account
    # (e.g. one outlet's series into its own payment account). Empty = any invoice.
    invoice_ref_regex: Mapped[str | None] = mapped_column(String(200))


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
    # Files locked by the user (offered after the Zoho sheet is downloaded); posting to Zoho locks them on its own.
    files_locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    files_locked_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RecoStatement(Base):
    """One money-received file in a reco session (a UPI statement, a card statement...).

    Each statement settles only the invoice amounts of its own payment modes (the UPI statement
    against the billing sheet's UPI column) and carries its own Zoho Deposit To account.
    """

    __tablename__ = "reco_statements"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    session_id: Mapped[int] = mapped_column(ForeignKey("reco_sessions.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"))
    profile_id: Mapped[int] = mapped_column(ForeignKey("source_profiles.id"))
    modes: Mapped[list | None] = mapped_column(JSON)  # None = every mode
    deposit_account_id: Mapped[int | None] = mapped_column(ForeignKey("deposit_accounts.id"))
    deposit_to: Mapped[str | None] = mapped_column(String(200))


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
    # Right side: the statement the line came from. Left side: the invoice the leg belongs to
    # (one billing row = one invoice, with one leg per payment mode).
    statement_id: Mapped[int | None] = mapped_column(ForeignKey("reco_statements.id", ondelete="CASCADE"))
    invoice_key: Mapped[str | None] = mapped_column(String(200))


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
    # Receipts recorded without a statement line (cash): the account they were recorded to.
    deposit_account_id: Mapped[int | None] = mapped_column(ForeignKey("deposit_accounts.id"))
    deposit_to: Mapped[str | None] = mapped_column(String(200))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # written to Zoho directly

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

    Banking (and later Bills) pick ledger accounts from here, never from free text."""

    __tablename__ = "ledger_accounts"
    __table_args__ = (UniqueConstraint("org_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    account_type: Mapped[str | None] = mapped_column(String(60))
    code: Mapped[str | None] = mapped_column(String(60))
    parent: Mapped[str | None] = mapped_column(String(200))
    external_account_id: Mapped[str | None] = mapped_column(String(60))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


# ---- Banking ------------------------------------------------------------------------
class BankSession(Base):
    """One bank account's statement for a period: matched to open invoices and bills, the rest mapped to ledgers."""

    __tablename__ = "bank_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"))
    name: Mapped[str] = mapped_column(String(200))
    # The Zoho bank account this statement belongs to (Deposit To / Paid Through on every output).
    # Empty for a session read from every bank account at once: then each line carries its own bank_account_id.
    bank_account_id: Mapped[int | None] = mapped_column(ForeignKey("deposit_accounts.id"))
    bank_account: Mapped[str] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(10), default="file", server_default="file")  # file | zoho
    statement_upload_id: Mapped[int | None] = mapped_column(ForeignKey("uploads.id"))
    statement_profile_id: Mapped[int | None] = mapped_column(ForeignKey("source_profiles.id"))
    invoices_upload_id: Mapped[int | None] = mapped_column(ForeignKey("uploads.id"))
    invoices_profile_id: Mapped[int | None] = mapped_column(ForeignKey("source_profiles.id"))
    bills_upload_id: Mapped[int | None] = mapped_column(ForeignKey("uploads.id"))
    bills_profile_id: Mapped[int | None] = mapped_column(ForeignKey("source_profiles.id"))
    rules: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | ready | failed
    stats: Mapped[dict | None] = mapped_column(JSON)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"))
    locked_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BankOpenItem(Base):
    """An open Zoho invoice (INV) or bill (BILL) a bank line may settle."""

    __tablename__ = "bank_open_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"))
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    session_id: Mapped[int] = mapped_column(ForeignKey("bank_sessions.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(4))  # INV | BILL
    row_no: Mapped[int] = mapped_column(Integer)
    date: Mapped[dt.date | None] = mapped_column(Date)
    number: Mapped[str | None] = mapped_column(String(120))
    party: Mapped[str | None] = mapped_column(String(200))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))  # balance due
    total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    external_id: Mapped[str | None] = mapped_column(String(60))  # Zoho invoice_id / bill_id
    party_external_id: Mapped[str | None] = mapped_column(String(60))  # Zoho customer_id / vendor_id


class BankMatch(Base):
    __tablename__ = "bank_matches"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"))
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    session_id: Mapped[int] = mapped_column(ForeignKey("bank_sessions.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # INV (customer payment) | BILL (vendor payment)
    pass_name: Mapped[str] = mapped_column(String(40))
    score: Mapped[int] = mapped_column(Integer)
    confidence: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str] = mapped_column(Text)
    difference: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    line_ids: Mapped[list] = mapped_column(JSON)
    item_ids: Mapped[list] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="proposed")  # proposed | accepted | rejected
    note: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    export_id: Mapped[int | None] = mapped_column(ForeignKey("bank_exports.id"))


class BankLine(Base):
    __tablename__ = "bank_lines"
    __table_args__ = (Index("ix_bank_lines_session_status", "session_id", "status"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"))
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    session_id: Mapped[int] = mapped_column(ForeignKey("bank_sessions.id", ondelete="CASCADE"))
    row_no: Mapped[int] = mapped_column(Integer)
    date: Mapped[dt.date | None] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))  # positive = credit (money in), negative = debit
    direction: Mapped[str] = mapped_column(String(2))  # CR | DR
    narration: Mapped[str | None] = mapped_column(Text)
    reference: Mapped[str | None] = mapped_column(String(120))
    balance: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    # Read from the narration
    channel: Mapped[str | None] = mapped_column(String(20))  # UPI | NEFT | RTGS | IMPS | CHEQUE | ...
    party: Mapped[str | None] = mapped_column(String(200))
    party_ref: Mapped[str | None] = mapped_column(String(120))  # UPI ID / UTR / RRN
    external_id: Mapped[str | None] = mapped_column(String(60))  # Zoho uncategorized transaction_id
    # The bank account this line is in, when the session reads every account (else the session's account)
    bank_account_id: Mapped[int | None] = mapped_column(ForeignKey("deposit_accounts.id"))
    # Mapping (for lines not settled by a match)
    category: Mapped[str | None] = mapped_column(String(30))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("ledger_accounts.id"))
    contact: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)
    suggestion: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open | approved | skipped | exported
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    export_id: Mapped[int | None] = mapped_column(ForeignKey("bank_exports.id"))


class BankRule(Base):
    """A learned mapping: narration contains PATTERN (and direction) -> category, account, contact."""

    __tablename__ = "bank_rules"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"))
    pattern: Mapped[str] = mapped_column(String(200))
    direction: Mapped[str] = mapped_column(String(3), default="ANY")  # CR | DR | ANY
    category: Mapped[str] = mapped_column(String(30))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("ledger_accounts.id"))
    contact: Mapped[str | None] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    hits: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BankHistory(Base):
    """How a payment in or out of the company's banks was booked in Zoho before (read back from Zoho, kept per org).

    Banking learns from it: the same payee (UPI ID, account, name) booked to the same account before -> suggest that again."""

    __tablename__ = "bank_history"
    __table_args__ = (UniqueConstraint("org_id", "source", "external_id"), Index("ix_bank_history_org_key", "org_id", "party_key"))
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    source: Mapped[str] = mapped_column(String(20))  # bank_txn | expense
    external_id: Mapped[str] = mapped_column(String(60))
    date: Mapped[dt.date | None] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))  # always positive
    direction: Mapped[str] = mapped_column(String(2))  # CR money in | DR money out
    text: Mapped[str | None] = mapped_column(Text)  # description, payee, reference as Zoho has them
    party_key: Mapped[str | None] = mapped_column(String(200))
    party_ref: Mapped[str | None] = mapped_column(String(120))  # UPI ID when the text carries one
    txn_type: Mapped[str | None] = mapped_column(String(40))  # Zoho transaction_type
    category: Mapped[str | None] = mapped_column(String(30))  # the app's category it maps to
    account_name: Mapped[str | None] = mapped_column(String(200))  # the other side: expense / ledger account
    contact: Mapped[str | None] = mapped_column(String(200))
    bank_external_id: Mapped[str | None] = mapped_column(String(60))


class BankExport(Base):
    __tablename__ = "bank_exports"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"))
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    session_id: Mapped[int] = mapped_column(ForeignKey("bank_sessions.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(30))  # customer_payments | vendor_payments | expenses | journals
    format: Mapped[str] = mapped_column(String(10))
    storage_key: Mapped[str] = mapped_column(String(300))
    rows: Mapped[int] = mapped_column(Integer)
    total: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---- Bills --------------------------------------------------------------------------
class Vendor(Base):
    """An org's vendors, from Zoho's Vendors export (later the API). Bills pick vendors from here, never free text."""

    __tablename__ = "vendors"
    __table_args__ = (UniqueConstraint("org_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))  # Zoho display name, what the import sheet must carry
    company_name: Mapped[str | None] = mapped_column(String(200))
    gstin: Mapped[str | None] = mapped_column(String(15), index=True)
    pan: Mapped[str | None] = mapped_column(String(10))
    gst_treatment: Mapped[str | None] = mapped_column(String(60))
    place: Mapped[str | None] = mapped_column(String(60))
    external_contact_id: Mapped[str | None] = mapped_column(String(60))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    history: Mapped[dict | None] = mapped_column(JSON)  # the account on this vendor's recent Zoho bills/expenses, and when read
    tds_external_id: Mapped[str | None] = mapped_column(String(60))  # the vendor's default TDS in Zoho (contact tds_tax_id)


class BillBatch(Base):
    """A folder of purchase bills read together, mapped, approved and sent to Zoho."""

    __tablename__ = "bill_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"))
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | ready | failed
    source: Mapped[str] = mapped_column(String(10), default="files", server_default="files")  # files | gstr2b
    source_upload_id: Mapped[int | None] = mapped_column(ForeignKey("uploads.id"))  # the GSTR-2B file
    stats: Mapped[dict | None] = mapped_column(JSON)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BillExport(Base):
    __tablename__ = "bill_exports"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"))
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    batch_id: Mapped[int] = mapped_column(ForeignKey("bill_batches.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # bills | expenses | files
    format: Mapped[str] = mapped_column(String(10))
    storage_key: Mapped[str] = mapped_column(String(300))
    rows: Mapped[int] = mapped_column(Integer)
    total: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Bill(Base):
    """One purchase document. With a vendor it goes to Zoho as a Bill; without one, as an Expense.

    lines holds what is posted: [{"taxable": "1000.00", "rate": "18"}], plus optional "discount" (the line's discount
    amount, taxable being the amount before it) and "itc" (eligible | ineligible_section17 | ineligible_others);
    Zoho computes the tax from the rate, and adjustment carries the bill's round-off. What was read from the file is kept in extracted."""

    __tablename__ = "bills"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("bill_batches.id", ondelete="CASCADE"), index=True)
    upload_id: Mapped[int | None] = mapped_column(ForeignKey("uploads.id"))
    source: Mapped[str] = mapped_column(String(20), default="upload")  # upload | gstr2b
    filename: Mapped[str | None] = mapped_column(String(300))
    file_sha256: Mapped[str | None] = mapped_column(String(64))
    read_method: Mapped[str | None] = mapped_column(String(10))  # text | ocr | sheet | none
    read_quality: Mapped[str | None] = mapped_column(String(10))  # good | partial | unread
    raw_text: Mapped[str | None] = mapped_column(Text)
    extracted: Mapped[dict | None] = mapped_column(JSON)
    warnings: Mapped[list | None] = mapped_column(JSON)
    supplier_name: Mapped[str | None] = mapped_column(String(200))  # as printed on the bill
    vendor_gstin: Mapped[str | None] = mapped_column(String(15))
    vendor_id: Mapped[int | None] = mapped_column(ForeignKey("vendors.id"))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("ledger_accounts.id"))
    paid_through_id: Mapped[int | None] = mapped_column(ForeignKey("deposit_accounts.id"))
    bill_no: Mapped[str | None] = mapped_column(String(60))
    bill_date: Mapped[dt.date | None] = mapped_column(Date)
    due_date: Mapped[dt.date | None] = mapped_column(Date)
    inter_state: Mapped[bool] = mapped_column(Boolean, default=False)
    lines: Mapped[list | None] = mapped_column(JSON)
    cess: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    adjustment: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    # Zoho's bill-level discount: the amount, and the % when it was given as one; before tax it lowers the GST
    discount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    discount_percent: Mapped[Decimal | None] = mapped_column(Numeric(7, 4))
    discount_before_tax: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    reverse_charge_set: Mapped[bool | None] = mapped_column("reverse_charge", Boolean)  # None: as the GSTR-2B or the bill says
    reference_no: Mapped[str | None] = mapped_column(String(100))  # Zoho's "Order Number" / reference#
    location_id: Mapped[str | None] = mapped_column(String(40))  # Zoho location (branch); None = Zoho's default
    total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    notes: Mapped[str | None] = mapped_column(Text)
    suggestion: Mapped[dict | None] = mapped_column(JSON)
    tds_tax_id: Mapped[int | None] = mapped_column(ForeignKey("tds_taxes.id"))  # TDS deducted on the bill, as set up in Zoho
    duplicate_of: Mapped[int | None] = mapped_column(Integer)  # another bill's id
    duplicate_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    edited: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # saved by a person: suggestions no longer fill it
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | approved | skipped | exported
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    export_id: Mapped[int | None] = mapped_column(ForeignKey("bill_exports.id"))
    files_export_id: Mapped[int | None] = mapped_column(ForeignKey("bill_exports.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class BillMemory(Base):
    """What was approved before for a supplier (by GSTIN, else by name): vendor, account, paid through."""

    __tablename__ = "bill_memory"
    __table_args__ = (UniqueConstraint("org_id", "key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    key: Mapped[str] = mapped_column(String(220))  # "gstin:29ABCDE1234F1Z5" or "name:acme traders"
    vendor_id: Mapped[int | None] = mapped_column(ForeignKey("vendors.id"))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("ledger_accounts.id"))
    paid_through_id: Mapped[int | None] = mapped_column(ForeignKey("deposit_accounts.id"))
    tds_tax_id: Mapped[int | None] = mapped_column(ForeignKey("tds_taxes.id"))
    hits: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class TdsTax(Base):
    """An org's TDS rates as set up in Zoho (Settings > Taxes > TDS), synced from Zoho. Bills pick TDS from here only."""

    __tablename__ = "tds_taxes"
    __table_args__ = (UniqueConstraint("org_id", "external_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    external_id: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(200))
    rate: Mapped[Decimal] = mapped_column(Numeric(7, 4))
    section: Mapped[str | None] = mapped_column(String(80))  # Zoho's tax_specific_type, e.g. professional_fees
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


# ---- Sales ------------------------------------------------------------------------------
class Customer(Base):
    """An org's customers, synced from Zoho. Sales invoices pick customers from here, never free text."""

    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("org_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))  # Zoho display name
    company_name: Mapped[str | None] = mapped_column(String(200))
    gstin: Mapped[str | None] = mapped_column(String(15), index=True)
    pan: Mapped[str | None] = mapped_column(String(10))
    gst_treatment: Mapped[str | None] = mapped_column(String(60))
    place: Mapped[str | None] = mapped_column(String(60))
    external_contact_id: Mapped[str | None] = mapped_column(String(60))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


class SalesBatch(Base):
    """Sales invoices read together (a folder of invoice files, or one GSTR-1), approved and posted to Zoho."""

    __tablename__ = "sales_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"))
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | ready | failed
    source: Mapped[str] = mapped_column(String(10), default="files", server_default="files")  # files | gstr1 | eco
    source_upload_id: Mapped[int | None] = mapped_column(ForeignKey("uploads.id"))  # the GSTR-1 file
    stats: Mapped[dict | None] = mapped_column(JSON)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SalesInvoice(Base):
    """One sales invoice. lines: [{"taxable": "1000.00", "rate": "18"}]; Zoho computes the tax from the rate."""

    __tablename__ = "sales_invoices"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("sales_batches.id", ondelete="CASCADE"), index=True)
    upload_id: Mapped[int | None] = mapped_column(ForeignKey("uploads.id"))
    source: Mapped[str] = mapped_column(String(20), default="upload")  # upload | gstr1
    kind: Mapped[str | None] = mapped_column(String(10))  # B2B | B2CL | B2C (from GSTR-1, or by GSTIN)
    filename: Mapped[str | None] = mapped_column(String(300))
    file_sha256: Mapped[str | None] = mapped_column(String(64))
    read_method: Mapped[str | None] = mapped_column(String(10))
    read_quality: Mapped[str | None] = mapped_column(String(10))
    raw_text: Mapped[str | None] = mapped_column(Text)
    extracted: Mapped[dict | None] = mapped_column(JSON)
    warnings: Mapped[list | None] = mapped_column(JSON)
    customer_name: Mapped[str | None] = mapped_column(String(200))  # as printed on the invoice
    customer_gstin: Mapped[str | None] = mapped_column(String(15))
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("ledger_accounts.id"))
    invoice_no: Mapped[str | None] = mapped_column(String(60))
    invoice_date: Mapped[dt.date | None] = mapped_column(Date)
    due_date: Mapped[dt.date | None] = mapped_column(Date)
    place_of_supply: Mapped[str | None] = mapped_column(String(2))  # GST state code, e.g. 29
    inter_state: Mapped[bool] = mapped_column(Boolean, default=False)
    lines: Mapped[list | None] = mapped_column(JSON)
    cess: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    adjustment: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    notes: Mapped[str | None] = mapped_column(Text)
    suggestion: Mapped[dict | None] = mapped_column(JSON)
    duplicate_of: Mapped[int | None] = mapped_column(Integer)
    duplicate_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    edited: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | approved | skipped | posted
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    # Marketplace sales (source eco): a credit note keeps its own number and points at the invoice it reduces.
    doc_type: Mapped[str] = mapped_column(String(12), default="invoice", server_default="invoice")  # invoice | credit_note | debit_note
    ref_invoice_no: Mapped[str | None] = mapped_column(String(60))
    order_id: Mapped[str | None] = mapped_column(String(100), index=True)
    marketplace: Mapped[str | None] = mapped_column(String(30))


class EcoSettings(Base):
    """Per org: how marketplace sales are billed (customer_mode marketplace | common | individual, and the B2C customer
    names), the vendor each marketplace is in Zoho, the TCS / TDS receivable accounts. config holds all of it."""

    __tablename__ = "eco_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), unique=True)
    config: Mapped[dict] = mapped_column(JSON, default=dict)


class EcoSettlement(Base):
    """A marketplace settlement report read into payouts, for one bank account."""

    __tablename__ = "eco_settlements"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    marketplace: Mapped[str] = mapped_column(String(30))
    format_key: Mapped[str | None] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(200))
    bank_account_id: Mapped[int | None] = mapped_column(ForeignKey("deposit_accounts.id"))
    upload_ids: Mapped[list | None] = mapped_column(JSON)
    stats: Mapped[dict | None] = mapped_column(JSON)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EcoPayout(Base):
    """One payout (one bank receipt): the sale value it settles, TCS, TDS, the marketplace's charges and what reached the bank.
    orders: [{order_id, doc_no, value, tcs, tds, net}]; others: charges and credits not tied to an order."""

    __tablename__ = "eco_payouts"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    settlement_id: Mapped[int] = mapped_column(ForeignKey("eco_settlements.id", ondelete="CASCADE"), index=True)
    ref: Mapped[str] = mapped_column(String(80), index=True)
    date: Mapped[dt.date | None] = mapped_column(Date)
    bank: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    sales: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    refunds: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    tcs: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    tds: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    charges: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    orders: Mapped[list | None] = mapped_column(JSON)
    others: Mapped[list | None] = mapped_column(JSON)
    problems: Mapped[list | None] = mapped_column(JSON)
    duplicate_of: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | approved | skipped | posted
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SalesMemory(Base):
    """What was approved before for a customer (by GSTIN, else name) or an HSN/SAC code: customer and income account."""

    __tablename__ = "sales_memory"
    __table_args__ = (UniqueConstraint("org_id", "key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    key: Mapped[str] = mapped_column(String(220))
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("ledger_accounts.id"))
    hits: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# ---- Audit (GST checks first) ------------------------------------------------------------
class ZohoDoc(Base):
    """A Zoho document read in full (a bill, invoice or expense with its lines and payments), kept for the audit checks.

    Read again only when Zoho's last-modified time changes, so re-runs cost few Zoho calls.
    """

    __tablename__ = "zoho_docs"
    __table_args__ = (UniqueConstraint("org_id", "kind", "zoho_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    kind: Mapped[str] = mapped_column(String(12))  # bill | invoice | expense
    zoho_id: Mapped[str] = mapped_column(String(120))
    number: Mapped[str | None] = mapped_column(String(80))
    date: Mapped[dt.date | None] = mapped_column(Date)
    modified: Mapped[str | None] = mapped_column(String(40))  # Zoho's last_modified_time when read
    data: Mapped[dict] = mapped_column(JSON)  # the document as the checks see it (see app.audit.fetch)
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AuditRun(Base):
    """One run of an area's checks (GST first) for an org and a period, read from the org's Zoho books."""

    __tablename__ = "audit_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"))
    area: Mapped[str] = mapped_column(String(20), default="gst")  # gst | income_tax | labour | accounting
    period_from: Mapped[dt.date] = mapped_column(Date)
    period_to: Mapped[dt.date] = mapped_column(Date)
    as_of: Mapped[dt.date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | ready | partial | failed
    stats: Mapped[dict | None] = mapped_column(JSON)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditFinding(Base):
    """One exception a check found: a document (or one line of it), its figures, and the reviewer's tick and remark."""

    __tablename__ = "audit_findings"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("audit_runs.id", ondelete="CASCADE"), index=True)
    check: Mapped[str] = mapped_column(String(30))
    key: Mapped[str] = mapped_column(String(160))  # the same document/line in a later run carries the review over
    level: Mapped[str | None] = mapped_column(String(20))  # blocked | restricted (credit check)
    doc_kind: Mapped[str] = mapped_column(String(12))
    zoho_id: Mapped[str | None] = mapped_column(String(120))
    doc_no: Mapped[str | None] = mapped_column(String(80))
    doc_date: Mapped[dt.date | None] = mapped_column(Date)
    party: Mapped[str | None] = mapped_column(String(200))
    amount: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    tax: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    data: Mapped[dict] = mapped_column(JSON)
    reviewed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    remark: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReturnFile(Base):
    """A GST return uploaded for the returns-vs-books reconciliation (GSTR-1, GSTR-3B, GSTR-2A or GSTR-2B), as read."""

    __tablename__ = "return_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # GSTR1 | GSTR3B | GSTR2A | GSTR2B
    period: Mapped[str | None] = mapped_column(String(7))  # YYYY-MM, the return period
    fy: Mapped[str | None] = mapped_column(String(7))  # 2025-26
    gstin: Mapped[str | None] = mapped_column(String(15))
    source: Mapped[str] = mapped_column(String(10))  # json | excel | pdf
    filename: Mapped[str] = mapped_column(String(255))
    upload_id: Mapped[int | None] = mapped_column(ForeignKey("uploads.id"))
    data: Mapped[dict] = mapped_column(JSON)  # {"tables": {...}, "docs": [...]}
    warnings: Mapped[list | None] = mapped_column(JSON)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ReturnReco(Base):
    """A financial year's returns-vs-books reconciliation: month-wise tables and the annual ITC statement."""

    __tablename__ = "return_recos"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"))
    fy: Mapped[str] = mapped_column(String(7))
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | ready | partial | failed
    result: Mapped[dict | None] = mapped_column(JSON)
    overrides: Mapped[dict | None] = mapped_column(JSON)  # annual ITC lines changed by hand: {"2": {"cgst":..,"sgst":..,"igst":..,"note":..}}
    stats: Mapped[dict | None] = mapped_column(JSON)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditSetting(Base):
    """Per org: the LUT numbers filed for each financial year, and whether the invoice template prints the LUT."""

    __tablename__ = "audit_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), unique=True)
    luts: Mapped[list | None] = mapped_column(JSON)  # [{"fy": "2026-27", "lut": "AD290326001234X", "filed_on": "2026-03-28"}]
    lut_on_template: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class BooksFile(Base):
    """A books file uploaded for the audit in place of reading Zoho through the API: a module export or register of invoices, credit
    notes, bills, expenses, vendor credits or payments, as read (see app.audit.registers)."""

    __tablename__ = "books_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # invoice | creditnote | customerpayment | bill | expense | vendorcredit | vendorpayment
    filename: Mapped[str] = mapped_column(String(255))
    upload_id: Mapped[int | None] = mapped_column(ForeignKey("uploads.id"))
    date_from: Mapped[dt.date | None] = mapped_column(Date)  # the period the file covers (its own title, else its first and last date)
    date_to: Mapped[dt.date | None] = mapped_column(Date)
    count: Mapped[int] = mapped_column(Integer, default=0)  # documents, or payments
    data: Mapped[dict] = mapped_column(JSON)  # {"docs" | "payments": [...], "columns", "gaps", "skipped", "lines"}
    warnings: Mapped[list | None] = mapped_column(JSON)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ItcLine(Base):
    """One document in the ITC review of a financial year: a GSTR-2A/2B document, a books purchase document, or both matched, or a line
    brought forward from the previous year's review. Its status (claimed, carried forward, ...) is set by the user and kept across re-runs."""

    __tablename__ = "itc_lines"
    __table_args__ = (UniqueConstraint("org_id", "reg", "fy", "key", name="uq_itc_lines_org_reg_fy_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    reg: Mapped[str] = mapped_column(String(15), default="", server_default="")  # the GSTIN, "" for the main one (app.audit.regs)
    fy: Mapped[str] = mapped_column(String(7))
    key: Mapped[str] = mapped_column(String(120))  # GSTIN|I or C|normalised number
    group: Mapped[str] = mapped_column(String(12))  # matched | differs | two_only | books_only | bf
    doc_type: Mapped[str] = mapped_column(String(12))  # invoice | debit note | credit note
    gstin: Mapped[str] = mapped_column(String(15), default="")
    party: Mapped[str] = mapped_column(String(255), default="")
    doc_no: Mapped[str] = mapped_column(String(80), default="")
    doc_date: Mapped[dt.date | None] = mapped_column(Date)
    two: Mapped[dict | None] = mapped_column(JSON)  # {"kind", "period", "taxable", "igst", "cgst", "sgst", "cess"} as in the return
    books: Mapped[dict | None] = mapped_column(JSON)  # {"kind", "id", "number", "date", "taxable", "igst", "cgst", "sgst", "cess"}
    suggested: Mapped[str | None] = mapped_column(String(20))
    why: Mapped[str | None] = mapped_column(String(255))  # why that status is suggested
    status: Mapped[str | None] = mapped_column(String(20))  # claimed | claimed_next | carried_forward | reversed | lapsed
    note: Mapped[str | None] = mapped_column(String(500))
    set_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    bf_from_id: Mapped[int | None] = mapped_column(ForeignKey("itc_lines.id", ondelete="SET NULL"))
    origin_fy: Mapped[str | None] = mapped_column(String(7))  # the year the document belongs to, for a brought-forward line
    seen: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")  # still found by the latest run


class GstApproval(Base):
    """A financial year's reconciliation approved: area itc (the ITC review) or gstr1. While it stands the statuses are locked."""

    __tablename__ = "gst_approvals"
    __table_args__ = (UniqueConstraint("org_id", "reg", "fy", "area", name="uq_gst_approvals_org_reg_fy_area"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    reg: Mapped[str] = mapped_column(String(15), default="", server_default="")  # the GSTIN, "" for the main one (app.audit.regs)
    fy: Mapped[str] = mapped_column(String(7))
    area: Mapped[str] = mapped_column(String(10))
    totals: Mapped[dict | None] = mapped_column(JSON)  # status -> heads, as approved
    approved_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GstAnnual(Base):
    """A year's GSTR-9 / GSTR-9C: the figures are worked out each time from the approved reconciliations; what is kept is the
    figures typed in or changed by hand, each with its reason: {"gstr9": {"4E": {...heads, "note", "by", "at"}}, "gstr9c": {...}}."""

    __tablename__ = "gst_annuals"
    __table_args__ = (UniqueConstraint("org_id", "reg", "fy", name="uq_gst_annuals_org_reg_fy"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    reg: Mapped[str] = mapped_column(String(15), default="", server_default="")  # the GSTIN, "" for the main one (app.audit.regs)
    fy: Mapped[str] = mapped_column(String(7))
    overrides: Mapped[dict | None] = mapped_column(JSON)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ItcRule(Base):
    """A firm's change to the blocked/restricted credit rules: a built-in rule switched off, or a rule of its own."""

    __tablename__ = "itc_rules"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    builtin: Mapped[str | None] = mapped_column(String(40))  # set: this row only switches that built-in rule on/off
    match: Mapped[str] = mapped_column(String(10), default="account")  # hsn | account
    pattern: Mapped[str] = mapped_column(String(120), default="")  # HSN/SAC prefix, or words in the account name
    category: Mapped[str] = mapped_column(String(120), default="")
    level: Mapped[str] = mapped_column(String(20), default="blocked")  # blocked | restricted
    section: Mapped[str] = mapped_column(String(40), default="")
    note: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---- Financial statements --------------------------------------------------------------
class FsSet(Base):
    """One set of financial statements: a company's books for a period, with last year as the comparative."""

    __tablename__ = "fs_sets"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    period_from: Mapped[dt.date] = mapped_column(Date)
    period_to: Mapped[dt.date] = mapped_column(Date)
    prior_from: Mapped[dt.date | None] = mapped_column(Date)
    prior_to: Mapped[dt.date | None] = mapped_column(Date)
    # {"layout": "vertical"|"t", "unit": 1|100|1000|100000|..., "profit_to": head, "opening_stock": {"cur":..,"pri":..}}
    settings: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(12), default="draft")  # draft | final
    final_result: Mapped[dict | None] = mapped_column(JSON)  # the statements as finalised (kept even if the mapping changes)
    final_entity: Mapped[str | None] = mapped_column(String(20))
    finalised_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    finalised_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FsTrialBalance(Base):
    """A trial balance read for a set: this year's or last year's, from Zoho's report or an uploaded export.

    pending: read with issues the user has not accepted yet (a pop-up asks); active: the one the statements use."""

    __tablename__ = "fs_trial_balances"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    set_id: Mapped[int] = mapped_column(ForeignKey("fs_sets.id", ondelete="CASCADE"), index=True)
    which: Mapped[str] = mapped_column(String(8))  # cur | pri
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending | active | replaced
    source: Mapped[str] = mapped_column(String(10))  # zoho | upload
    period_from: Mapped[dt.date | None] = mapped_column(Date)
    period_to: Mapped[dt.date | None] = mapped_column(Date)
    filename: Mapped[str | None] = mapped_column(String(255))
    upload_id: Mapped[int | None] = mapped_column(ForeignKey("uploads.id"))
    rows: Mapped[list] = mapped_column(JSON)  # [{"name","code","zoho_id","type","group","debit","credit"}]
    totals: Mapped[dict | None] = mapped_column(JSON)
    issues: Mapped[list | None] = mapped_column(JSON)  # what the pop-up showed
    raw: Mapped[dict | None] = mapped_column(JSON)  # a trimmed copy of Zoho's answer, to check field names on the first live pull
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    accepted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class FsMapping(Base):
    """A company's ledger mapped to a sub-schedule (app.fs.catalog.SUBS), confirmed by a user and kept for later years."""

    __tablename__ = "fs_mappings"
    __table_args__ = (UniqueConstraint("org_id", "name_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    name_key: Mapped[str] = mapped_column(String(200))  # the ledger name, lower case, single spaces
    ledger_name: Mapped[str] = mapped_column(String(200))
    zoho_account_id: Mapped[str | None] = mapped_column(String(60))
    sub: Mapped[str] = mapped_column(String(30))
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class FsAdjustment(Base):
    """A year-end adjustment entry for a set (depreciation, provisions, closing stock...): balanced lines on ledgers from
    the trial balance or the synced Chart of Accounts. Shown as its own column, and offered as a Zoho manual journal sheet."""

    __tablename__ = "fs_adjustments"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    set_id: Mapped[int] = mapped_column(ForeignKey("fs_sets.id", ondelete="CASCADE"), index=True)
    entry_no: Mapped[int] = mapped_column(Integer)
    date: Mapped[dt.date] = mapped_column(Date)
    narration: Mapped[str] = mapped_column(Text)
    lines: Mapped[list] = mapped_column(JSON)  # [{"name","zoho_account_id","debit","credit"}]
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---- Fixed asset register --------------------------------------------------------------
class FaAsset(Base):
    """One asset in a company's fixed asset register, from a Zoho bill / expense / journal line, an Excel upload or typed in.

    Kept across years; each year's depreciation is worked out from it (app.fa.engine). overrides holds, per year end, the
    books' figure the user chose to keep where the register's own figure differed."""

    __tablename__ = "fa_assets"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    asset_no: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(300))
    cls: Mapped[str] = mapped_column(String(30))  # a fixed asset sub-schedule of app.fs.catalog (ppe_computers, ...)
    it_block: Mapped[str | None] = mapped_column(String(20))  # None: the class's usual block (app.fa.rates.CLASS_BLOCK)
    vendor: Mapped[str | None] = mapped_column(String(200))
    bill_no: Mapped[str | None] = mapped_column(String(80))
    bill_date: Mapped[dt.date] = mapped_column(Date)
    put_to_use: Mapped[dt.date | None] = mapped_column(Date)
    cost: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    units: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))  # quantity, when the bill gives one (cost is the total)
    ledger_name: Mapped[str | None] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(10))  # zoho | tally | upload | manual
    source_ref: Mapped[dict | None] = mapped_column(JSON)  # {"type", "id", "line", "account_id"} of the Zoho document
    opening: Mapped[dict | None] = mapped_column(JSON)  # {"as_at", "acc_dep"} when brought in with depreciation to date
    life: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))  # the asset's own useful life / residual % / rate, if any
    residual: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    rate: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    disposal_date: Mapped[dt.date | None] = mapped_column(Date)
    sale_value: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    overrides: Mapped[dict | None] = mapped_column(JSON)
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class FaImport(Base):
    """Assets read from Zoho or an uploaded sheet, waiting for the user to look at them (a pop-up) before they are kept."""

    __tablename__ = "fa_imports"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    source: Mapped[str] = mapped_column(String(10))
    filename: Mapped[str | None] = mapped_column(String(255))
    rows: Mapped[list] = mapped_column(JSON)
    issues: Mapped[list | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending | kept | discarded
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---- Zoho Books connection -------------------------------------------------------------
class ZohoApp(Base):
    """A firm's Zoho API client (api-console.zoho.in > Server-based Application). The secret is stored encrypted."""

    __tablename__ = "zoho_apps"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), unique=True)
    data_center: Mapped[str] = mapped_column(String(10), default="in")  # in | com | eu | au | jp | ca | sa | uk
    client_id: Mapped[str] = mapped_column(String(120))
    client_secret_enc: Mapped[str] = mapped_column(Text)
    redirect_uri: Mapped[str] = mapped_column(String(300))
    updated_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ZohoLogin(Base):
    """One Zoho account the firm signed in with (a firm can have several, e.g. one on the US and one on the India data
    center). Each sees many Zoho Books organizations; tokens are stored encrypted."""

    __tablename__ = "zoho_logins"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    label: Mapped[str | None] = mapped_column(String(120))  # the admin's name for it, e.g. the Zoho email
    data_center: Mapped[str | None] = mapped_column(String(10))  # in | com | eu ...
    status: Mapped[str] = mapped_column(String(20), default="connected")  # connected | error
    api_domain: Mapped[str] = mapped_column(String(120))  # e.g. https://www.zohoapis.in
    accounts_domain: Mapped[str] = mapped_column(String(120))  # e.g. https://accounts.zoho.in
    refresh_token_enc: Mapped[str] = mapped_column(Text)
    access_token_enc: Mapped[str | None] = mapped_column(Text)
    access_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    organizations: Mapped[list | None] = mapped_column(JSON)  # every Zoho Books organization this sign-in can see
    organizations_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scopes: Mapped[str | None] = mapped_column(Text)  # what this sign-in was granted; older than SCOPES means sign in again
    last_error: Mapped[str | None] = mapped_column(Text)
    connected_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    connected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ZohoConnection(Base):
    """Which Zoho Books organization an app org is. One Zoho organization links to one app org."""

    __tablename__ = "zoho_connections"
    __table_args__ = (UniqueConstraint("firm_id", "zoho_org_id", name="uq_zoho_connections_zoho_org"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), unique=True)
    zoho_org_id: Mapped[str] = mapped_column(String(40))
    zoho_org_name: Mapped[str | None] = mapped_column(String(200))
    login_id: Mapped[int | None] = mapped_column(ForeignKey("zoho_logins.id", ondelete="SET NULL"))  # the sign-in that reaches it
    last_sync: Mapped[dict | None] = mapped_column(JSON)
    linked_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ZohoPost(Base):
    """Every write to Zoho. One live row per (entity, action): a second post of the same thing is refused.
    status: posting (sent, answer not yet stored) | posted | failed."""

    __tablename__ = "zoho_posts"
    __table_args__ = (Index("uq_zoho_posts_live", "entity_type", "entity_id", "action", unique=True,
                            postgresql_where="status in ('posting', 'posted')"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"))
    entity_type: Mapped[str] = mapped_column(String(30))  # bank_line | bank_match | bill | vendor (entity_id = org)
    entity_id: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(40))
    request: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(10), default="posting")
    zoho_id: Mapped[str | None] = mapped_column(String(60))
    response: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    posted_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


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
    "bank_sessions",
    "bank_open_items",
    "bank_matches",
    "bank_lines",
    "bank_rules",
    "bank_exports",
    "vendors",
    "bill_batches",
    "bill_exports",
    "bills",
    "bill_memory",
    "zoho_apps",
    "zoho_logins",
    "zoho_connections",
    "zoho_posts",
)
# Built-in rows (firm_id null) are readable by every firm.
RLS_SHARED_TABLES = ("source_profiles", "rule_sets")


# ---- Tally connector -------------------------------------------------------------------
class TallyConnector(Base):
    """A Tally connector program installed beside Tally (e.g. on the office server).

    It calls the app over HTTPS with its key (only the key's hash is kept), reports what Tally has open,
    and runs the XML requests queued for it against Tally's own HTTP port. One firm can have several."""

    __tablename__ = "tally_connectors"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    key_prefix: Mapped[str] = mapped_column(String(16), unique=True)
    key_hash: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # {"version": connector version, "tally_url": ..., "tally_ok": bool, "tally_error": str, "product": "TallyPrime 6.2" ...}
    status: Mapped[dict | None] = mapped_column(JSON)
    # [{"name", "guid", "books_from", "starting_from", "ending_at", "gstin"}], read from Tally
    companies: Mapped[list | None] = mapped_column(JSON)
    companies_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TallyJob(Base):
    """One XML request for Tally, queued by the app and run by a connector: queued -> running -> done | failed."""

    __tablename__ = "tally_jobs"
    __table_args__ = (Index("ix_tally_jobs_queue", "connector_id", "status"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    connector_id: Mapped[int] = mapped_column(ForeignKey("tally_connectors.id"), index=True)
    org_id: Mapped[int | None] = mapped_column(ForeignKey("orgs.id"))
    kind: Mapped[str] = mapped_column(String(30))  # companies | groups | ledgers
    request_xml: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="queued")
    error: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[dict | None] = mapped_column(JSON)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---- the clients' own login (portal) ------------------------------------------------------------------------------
# Portal users are not Users: they have their own table, token and API (app.api.portal), so nothing that staff can call
# is ever open to them.
class PortalUser(Base):
    """A person at a client. A login works once they open their invite link and choose a password."""

    __tablename__ = "portal_users"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str | None] = mapped_column(String(200))
    totp_secret_enc: Mapped[str | None] = mapped_column(Text)
    totp_pending_enc: Mapped[str | None] = mapped_column(Text)  # shown as a QR code, not yet confirmed with a code
    invite_hash: Mapped[str | None] = mapped_column(String(64), index=True)  # sha256 of the one-time link's key
    invite_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # raised to sign them out everywhere
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PortalAccess(Base):
    """Which companies a portal user sees, and as what: admin | staff."""

    __tablename__ = "portal_access"
    __table_args__ = (UniqueConstraint("portal_user_id", "client_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    portal_user_id: Mapped[int] = mapped_column(ForeignKey("portal_users.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    level: Mapped[str] = mapped_column(String(10))


class PortalRequest(Base):
    """Documents asked of a client. open -> received (the client sent something) -> accepted; or back to open with a reply."""

    __tablename__ = "portal_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    note: Mapped[str | None] = mapped_column(Text)
    period: Mapped[str | None] = mapped_column(String(7))  # YYYY-MM
    due_on: Mapped[dt.date | None] = mapped_column(Date)
    admin_only: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    status: Mapped[str] = mapped_column(String(10), default="open")
    reply: Mapped[str | None] = mapped_column(Text)  # why it was sent back
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PortalFolder(Base):
    """A folder of the client's own bills and papers. One with a request_id is where that request's files go.
    admin_only is kept the same on everything below a private folder."""

    __tablename__ = "portal_folders"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("portal_folders.id"), index=True)
    request_id: Mapped[int | None] = mapped_column(ForeignKey("portal_requests.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    admin_only: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_by_portal: Mapped[int | None] = mapped_column(ForeignKey("portal_users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PortalDoc(Base):
    """A file from the client (from_client), in one of their folders and perhaps against a request; or one the firm
    put in the company folder (folder_id and request_id both empty). Kept encrypted on disk."""

    __tablename__ = "portal_docs"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    request_id: Mapped[int | None] = mapped_column(ForeignKey("portal_requests.id"), index=True)
    folder_id: Mapped[int | None] = mapped_column(ForeignKey("portal_folders.id"), index=True)
    category: Mapped[str | None] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    filename: Mapped[str] = mapped_column(String(300))
    storage_key: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    expires_on: Mapped[dt.date | None] = mapped_column(Date)
    admin_only: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    uploaded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    uploaded_by_portal: Mapped[int | None] = mapped_column(ForeignKey("portal_users.id"))
    via: Mapped[str | None] = mapped_column(String(10))  # email | whatsapp, when it didn't come through the client login
    sender: Mapped[str | None] = mapped_column(String(254))  # the address or mobile number it came from
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # the client's files only
    status: Mapped[str] = mapped_column(String(10), default="sent", server_default="sent")  # sent | received | again
    reply: Mapped[str | None] = mapped_column(String(300))  # why it is wanted again
    saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # a copy was saved at the firm
    used_in: Mapped[str | None] = mapped_column(String(10))  # bills | sales, with the batch it was read into
    used_batch_id: Mapped[int | None] = mapped_column(Integer)
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # the file is gone, this record stays

    @hybrid_property
    def from_client(self) -> bool:
        return self.uploaded_by_portal is not None or self.via is not None

    @from_client.inplace.expression
    @classmethod
    def _from_client(cls):
        return or_(cls.uploaded_by_portal.isnot(None), cls.via.isnot(None))


class ClientContact(Base):
    """A person at the client and where they write from, so that what they send finds its way to the client's folder."""

    __tablename__ = "client_contacts"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(254), index=True)  # lower case
    mobile: Mapped[str | None] = mapped_column(String(15), index=True)  # digits with the country code, as WhatsApp gives it
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Mailbox(Base):
    """The firm's address for bills. It is only read: nothing in it is changed, deleted or sent."""

    __tablename__ = "mailboxes"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), unique=True)
    address: Mapped[str] = mapped_column(String(254))
    host: Mapped[str] = mapped_column(String(200))
    username: Mapped[str] = mapped_column(String(254))
    password_enc: Mapped[str] = mapped_column(Text)
    uid_validity: Mapped[int | None] = mapped_column(BigInteger)
    last_uid: Mapped[int] = mapped_column(BigInteger, default=0)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # the last check that worked
    error: Mapped[str | None] = mapped_column(String(300))  # why the latest one didn't
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class InboundItem(Base):
    """One message that came in. waiting = a person has to say whose it is; its files are kept as InboundFile until then."""

    __tablename__ = "inbound_items"
    __table_args__ = (UniqueConstraint("firm_id", "digest", name="uq_inbound_digest"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("clients.id"), index=True)  # once filed
    via: Mapped[str] = mapped_column(String(10), default="email")
    digest: Mapped[str] = mapped_column(String(64))  # of the whole message, so that none is taken twice
    sender: Mapped[str] = mapped_column(String(254))
    sender_name: Mapped[str | None] = mapped_column(String(200))
    subject: Mapped[str | None] = mapped_column(String(300))
    text: Mapped[str | None] = mapped_column(Text)  # how it begins
    status: Mapped[str] = mapped_column(String(10), index=True)  # waiting | filed | empty | dropped
    reason: Mapped[str | None] = mapped_column(String(10))  # why it waits: unknown | several | unsure | team
    options: Mapped[list | None] = mapped_column(JSON)  # client ids it may belong to
    added: Mapped[int] = mapped_column(Integer, default=0)
    same: Mapped[int] = mapped_column(Integer, default=0)  # already in the folder
    problems: Mapped[list | None] = mapped_column(JSON)  # attachments that could not be taken, each with why
    folder_id: Mapped[int | None] = mapped_column(ForeignKey("portal_folders.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    done_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class WaAccount(Base):
    """The firm's WhatsApp number, connected through MSG91. Its webhook calls us with a key of which only the hash is kept."""

    __tablename__ = "wa_accounts"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), unique=True)
    number: Mapped[str] = mapped_column(String(15))  # digits with the country code
    authkey_enc: Mapped[str] = mapped_column(Text)
    hook_hash: Mapped[str] = mapped_column(String(64), unique=True)
    reply: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")  # tell a known sender how many files came
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # the webhook's last call
    error: Mapped[str | None] = mapped_column(String(300))
    asked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # when MSG91 was last asked which ready messages are approved
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class WaTemplate(Base):
    """A ready message: the only kind WhatsApp lets a business send when the person has not written in the last 24 hours. The
    firm writes it, WhatsApp approves it once. [Name], [Company], [Staff] and [Firm] fill themselves; any other [words] are asked."""

    __tablename__ = "wa_templates"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    title: Mapped[str] = mapped_column(String(60))
    hint: Mapped[str | None] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(String(80))  # its name at WhatsApp, a new one each time it is sent for approval
    namespace: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(10), default="draft", server_default="draft")  # draft | pending | approved | rejected
    reason: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class WaMessage(Base):
    """A photo or document that came by WhatsApp. Those one person sends together become one InboundItem."""

    __tablename__ = "wa_messages"
    __table_args__ = (UniqueConstraint("firm_id", "message_id", name="uq_wa_message"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    message_id: Mapped[str] = mapped_column(String(200))  # WhatsApp's own; it may tell us of a message more than once
    phone: Mapped[str] = mapped_column(String(15), index=True)
    name: Mapped[str | None] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20))  # image | document
    url: Mapped[str | None] = mapped_column(Text)
    filename: Mapped[str | None] = mapped_column(String(300))
    caption: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="new", index=True)  # new | done
    tries: Mapped[int] = mapped_column(Integer, default=0)
    item_id: Mapped[int | None] = mapped_column(ForeignKey("inbound_items.id", ondelete="SET NULL"))
    chat_message_id: Mapped[int | None] = mapped_column(ForeignKey("chat_messages.id", ondelete="SET NULL"))  # where it shows in Messages
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class InboundFile(Base):
    __tablename__ = "inbound_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("inbound_items.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(300))
    storage_key: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)


class PortalShare(Base):
    """A link that opens one master document for anyone who has it, for a few days. Only the hash of its key is kept."""

    __tablename__ = "portal_shares"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    doc_id: Mapped[int] = mapped_column(ForeignKey("portal_docs.id", ondelete="CASCADE"), index=True)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_by_portal: Mapped[int | None] = mapped_column(ForeignKey("portal_users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PortalBanner(Base):
    """A banner the firm shows its clients. client_ids empty = every client."""

    __tablename__ = "portal_banners"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    title: Mapped[str] = mapped_column(String(120))
    text: Mapped[str | None] = mapped_column(String(300))
    link_url: Mapped[str | None] = mapped_column(String(500))
    storage_key: Mapped[str | None] = mapped_column(String(300))
    client_ids: Mapped[list | None] = mapped_column(JSON)
    starts_on: Mapped[dt.date | None] = mapped_column(Date)
    ends_on: Mapped[dt.date | None] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TrackerKey(Base):
    """The key the firm's work tracker calls this app with (app.api.tracker). Only its hash is kept. One is in use at a time."""

    __tablename__ = "tracker_keys"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    access: Mapped[dict | None] = mapped_column(JSON)  # who and which clients follow the tracker's list (app.user_access); null = not in use


class TrackerSignin(Base):
    """A person on their way in from the work tracker (app.signin). Lives two minutes."""

    __tablename__ = "tracker_signins"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    challenge: Mapped[str] = mapped_column(String(43))  # the hash of the secret the browser keeps
    tries: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TrackerClient(Base):
    """A client the tracker shares, and the client here that it is."""

    __tablename__ = "tracker_clients"
    __table_args__ = (UniqueConstraint("firm_id", "tracker_id"), UniqueConstraint("client_id"))
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    tracker_id: Mapped[int] = mapped_column(Integer)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ClientTask(Base):
    """Work a client asks for in their login. The tracker makes a one-time task of it and owns the status from then on."""

    __tablename__ = "client_tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    details: Mapped[str | None] = mapped_column(Text)
    due_on: Mapped[dt.date] = mapped_column(Date)  # what the client asked for, until the firm changes it
    status: Mapped[str] = mapped_column(String(20), default="sent")  # app.portal.tasks: sent | the tracker's own | cancelling | cancelled | closed
    note: Mapped[str | None] = mapped_column(String(500))  # the firm's line for the client
    ref_number: Mapped[str | None] = mapped_column(String(80))
    completed_on: Mapped[dt.date | None] = mapped_column(Date)
    created_by_portal: Mapped[int | None] = mapped_column(ForeignKey("portal_users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ClientTaskFile(Base):
    """A file sent with a client's task. Kept encrypted on disk."""

    __tablename__ = "client_task_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("client_tasks.id"), index=True)
    filename: Mapped[str] = mapped_column(String(300))
    storage_key: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ComplianceItem(Base):
    """One compliance of one period, as the tracker shares it with the client. The tracker owns it: every sync replaces it."""

    __tablename__ = "compliance_items"
    __table_args__ = (UniqueConstraint("firm_id", "task_id"), Index("ix_compliance_items_client_due", "client_id", "due_on"))
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    task_id: Mapped[int] = mapped_column(Integer)  # the task's number in the tracker
    name: Mapped[str] = mapped_column(String(200))
    period: Mapped[str] = mapped_column(String(60))
    due_on: Mapped[dt.date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20))  # app.portal.compliance.STATUSES
    completed_on: Mapped[dt.date | None] = mapped_column(Date)
    ack_number: Mapped[str | None] = mapped_column(String(60))
    reason: Mapped[str | None] = mapped_column(String(500))
    ask: Mapped[str | None] = mapped_column(String(200))
    admin_only: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # of what is asked, not of the status
    request_id: Mapped[int | None] = mapped_column(ForeignKey("portal_requests.id", ondelete="SET NULL"), index=True)


class ChatGroup(Base):
    """A conversation: two of the staff (direct_key set), or a group. With a client_id it is about that client, and only
    staff with access to the client can be in it. The client's own people are only ever in one made with_client, which is
    said when it is made and never changes.

    With a wa_phone it is what one person and the firm write to each other on WhatsApp (app.portal.wachat). All staff with
    access to the client have it; until someone says whose number it is, only the firm's admins."""

    __tablename__ = "chat_groups"
    __table_args__ = (UniqueConstraint("firm_id", "direct_key"), UniqueConstraint("firm_id", "wa_phone", name="uq_chat_groups_wa"))
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("clients.id"), index=True)
    name: Mapped[str | None] = mapped_column(String(80))
    with_client: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    direct_key: Mapped[str | None] = mapped_column(String(40))  # "3-17": the two users' ids, smaller first
    wa_phone: Mapped[str | None] = mapped_column(String(15))  # digits with the country code
    wa_last_in: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # their last message; for 24 hours one may write freely
    wa_off: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # not a client: hidden, and nothing more is kept
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # none: they wrote first, on WhatsApp
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ChatMember(Base):
    """One of the staff (user_id) or of the client's people (portal_user_id)."""

    __tablename__ = "chat_members"
    __table_args__ = (UniqueConstraint("group_id", "user_id"), UniqueConstraint("group_id", "portal_user_id"),
                      CheckConstraint("num_nonnulls(user_id, portal_user_id) = 1", name="ck_chat_members_one"))
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("clients.id"), index=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("chat_groups.id"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    portal_user_id: Mapped[int | None] = mapped_column(ForeignKey("portal_users.id"), index=True)
    after_id: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # sees only the messages after this one
    read_id: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # has read up to this one
    delivered_id: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # their open app has fetched up to this one; what was read counts too
    left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (Index("ix_chat_messages_group", "group_id", "id"),
                      Index("ix_chat_messages_wa", "firm_id", "wa_id"), Index("ix_chat_messages_wa_req", "firm_id", "wa_req"),
                      CheckConstraint("num_nonnulls(user_id, portal_user_id) = 1 OR (wa_status IS NOT NULL AND portal_user_id IS NULL)", name="ck_chat_messages_who"))
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("clients.id"), index=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("chat_groups.id"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    portal_user_id: Mapped[int | None] = mapped_column(ForeignKey("portal_users.id"))
    note: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # "Ravi added Priya", written by the app
    body: Mapped[str] = mapped_column(Text, default="")
    first_body: Mapped[str | None] = mapped_column(Text)  # what it said before it was corrected
    reply_to_id: Mapped[int | None] = mapped_column(ForeignKey("chat_messages.id"))
    mentions: Mapped[list | None] = mapped_column(JSON)  # people as app.portal.chat numbers them: staff 5, a client's person -5
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pinned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pinned_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    # WhatsApp: in (theirs) | wait | going | sent | delivered | read | failed. Without a user_id it is theirs, or the app's own reply.
    wa_status: Mapped[str | None] = mapped_column(String(10))
    wa_id: Mapped[str | None] = mapped_column(String(200))  # WhatsApp's own number for it
    wa_req: Mapped[str | None] = mapped_column(String(200))  # MSG91's, for one of ours
    wa_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # when it was last handed over
    wa_note: Mapped[str | None] = mapped_column(String(300))  # said under it: why it failed, or what can't be shown here
    wa_template: Mapped[dict | None] = mapped_column(JSON)  # the ready message it is: name, namespace, values


class ChatFile(Base):
    """Kept encrypted on disk, like the clients' files. The same file sent again takes no more room (storage.again)."""

    __tablename__ = "chat_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("clients.id"), index=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("chat_groups.id"), index=True)
    message_id: Mapped[int] = mapped_column(ForeignKey("chat_messages.id"), index=True)
    filename: Mapped[str] = mapped_column(String(300))
    storage_key: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size: Mapped[int] = mapped_column(Integer)
    saved_to: Mapped[list | None] = mapped_column(JSON)  # master | folder | bills | sales, where a copy went


class TrackerNotice(Base):
    """A notice of a client, as the work tracker has it. Read only here; the tracker stays its owner."""

    __tablename__ = "tracker_notices"
    __table_args__ = (UniqueConstraint("firm_id", "tracker_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    tracker_id: Mapped[int] = mapped_column(Integer)
    area: Mapped[str] = mapped_column(String(12))  # gst | income_tax | roc | other
    act: Mapped[str] = mapped_column(String(200))
    name: Mapped[str] = mapped_column(String(200))
    number: Mapped[str] = mapped_column(String(200))
    dated: Mapped[dt.date] = mapped_column(Date)
    due_on: Mapped[dt.date] = mapped_column(Date)
    period: Mapped[str | None] = mapped_column(String(120))
    authority: Mapped[str] = mapped_column(String(300))
    amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    status: Mapped[str] = mapped_column(String(20))  # as in the tracker: open_reply_pending | reply_submitted | ph_scheduled | adjourned | completed
    handler: Mapped[str | None] = mapped_column(String(200))
    known: Mapped[dict | None] = mapped_column(JSON)  # the client's particulars there, to be hidden from an AI: app.drafting.notices.KnownIn


class TrackerNoticeFile(Base):
    __tablename__ = "tracker_notice_files"
    __table_args__ = (UniqueConstraint("notice_id", "tracker_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    notice_id: Mapped[int] = mapped_column(ForeignKey("tracker_notices.id"), index=True)
    tracker_id: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(String(60))
    filename: Mapped[str] = mapped_column(String(300))
    storage_key: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)


class Draft(Base):
    """A reply being written. What goes to an AI is made from it by app.drafting.pack, with private details as codes."""

    __tablename__ = "drafts"
    __table_args__ = (UniqueConstraint("firm_id", "tracker_notice"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    kind: Mapped[str] = mapped_column(String(12), default="notice", server_default="notice")
    tracker_notice: Mapped[int | None] = mapped_column(Integer)  # TrackerNotice.tracker_id; the draft outlives the notice's row here
    title: Mapped[str] = mapped_column(String(300))
    facts: Mapped[str] = mapped_column(Text, default="", server_default="")
    instructions: Mapped[str | None] = mapped_column(Text)  # when changed by hand
    codes: Mapped[dict | None] = mapped_column(JSON)  # "[GSTIN-1]" -> {"kind", "value"}; never leaves the server except to staff
    hide: Mapped[list | None] = mapped_column(JSON)  # words staff want hidden too
    show: Mapped[list | None] = mapped_column(JSON)  # what staff said is not private
    cleared: Mapped[dict | None] = mapped_column(JSON)  # who looked at the clean copy last: {"hash", "by", "at"}
    body: Mapped[str] = mapped_column(Text, default="", server_default="")  # the reply, as the HTML app.drafting.doc writes
    rev: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # raised with every change of the body
    points: Mapped[list | None] = mapped_column(JSON)
    needed: Mapped[list | None] = mapped_column(JSON)  # documents wanted from the client: [{"title", "asked"}]
    cited: Mapped[list | None] = mapped_column(JSON)  # the AI's own list of what it relied on
    warnings: Mapped[list | None] = mapped_column(JSON)  # about the codes in the answer that was pasted
    checks: Mapped[dict | None] = mapped_column(JSON)  # citation key -> {"by", "at"}
    status: Mapped[str] = mapped_column(String(10), default="drafting", server_default="drafting")  # drafting | review | approved
    note: Mapped[str | None] = mapped_column(Text)  # what the partner wants changed
    sent_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approvals: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # the tracker takes a copy after each
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class DraftFile(Base):
    """A file chosen for the AI, and the text read from it. The file itself never goes to the AI."""

    __tablename__ = "draft_files"
    __table_args__ = (UniqueConstraint("draft_id", "source"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    draft_id: Mapped[int] = mapped_column(ForeignKey("drafts.id"), index=True)
    source: Mapped[str] = mapped_column(String(80))  # tracker:5 | client:8 | reco:3 | itc:2:2024-25:29AAAA... | upload:<random>
    label: Mapped[str] = mapped_column(String(120))  # what it is, in words that name nobody
    filename: Mapped[str] = mapped_column(String(300))
    storage_key: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    picked: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    state: Mapped[str] = mapped_column(String(10), default="reading", server_default="reading")  # reading | ready | failed
    text: Mapped[str] = mapped_column(Text, default="", server_default="")
    names: Mapped[list | None] = mapped_column(JSON)  # parties found in a sheet's name columns
    scanned: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    warning: Mapped[str | None] = mapped_column(String(300))
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"))


class RegRules(Base):
    """What a firm asks for in a GST registration, once its admin has changed the list the app comes with (app.registration.rules)."""

    __tablename__ = "registration_rules"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), unique=True)
    items: Mapped[list | None] = mapped_column(JSON)  # None: the app's own list
    noc: Mapped[str | None] = mapped_column(Text)  # wording of the owner's consent; None: the app's own
    undertaking: Mapped[str | None] = mapped_column(Text)
    basis: Mapped[str | None] = mapped_column(String(300))  # the circular it follows
    checked_on: Mapped[dt.date | None] = mapped_column(Date)
    checked_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    rev: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Registration(Base):
    """A GST registration being applied for. The portal itself is worked by a person; this keeps what they need for it."""

    __tablename__ = "registrations"
    __table_args__ = (UniqueConstraint("firm_id", "tracker_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    source: Mapped[str] = mapped_column(String(10), default="staff")  # staff | client | tracker
    tracker_id: Mapped[int | None] = mapped_column(Integer)  # the registration in the work tracker, which owns the status there
    tracker_handler: Mapped[str | None] = mapped_column(String(120))
    handler_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    needed_by: Mapped[dt.date | None] = mapped_column(Date)
    details: Mapped[dict] = mapped_column(JSON, default=dict)  # app.registration.form
    rev: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # raised with every change of the details
    open_to_client: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # the questions
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # staff checked the details; the list follows from them
    list_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # from then on the client sees the list
    trn: Mapped[str | None] = mapped_column(String(20))
    trn_on: Mapped[dt.date | None] = mapped_column(Date)
    arn: Mapped[str | None] = mapped_column(String(20))
    arn_on: Mapped[dt.date | None] = mapped_column(Date)
    query_on: Mapped[dt.date | None] = mapped_column(Date)  # REG-03
    query_note: Mapped[str | None] = mapped_column(Text)
    replied_on: Mapped[dt.date | None] = mapped_column(Date)  # REG-04
    gstin: Mapped[str | None] = mapped_column(String(15))
    gstin_on: Mapped[dt.date | None] = mapped_column(Date)
    bank_added_on: Mapped[dt.date | None] = mapped_column(Date)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # given up or rejected
    closed_note: Mapped[str | None] = mapped_column(String(300))
    # One-time passwords pass through: encrypted, gone after ten minutes or when used, and never in a log.
    otp_wanted: Mapped[str | None] = mapped_column(String(10))  # mobile | email | both
    otp_mobile: Mapped[str | None] = mapped_column(Text)
    otp_email: Mapped[str | None] = mapped_column(Text)
    otp_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_by_portal: Mapped[int | None] = mapped_column(ForeignKey("portal_users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RegRemoved(Base):
    """A registration that a person deleted here. The work tracker may still have it, and must not bring it back."""

    __tablename__ = "registration_removed"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    registration_id: Mapped[int] = mapped_column(Integer)  # the number it had here
    tracker_id: Mapped[int | None] = mapped_column(Integer)  # None: the tracker had not made its own yet
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RegItem(Base):
    """One paper on a registration's checklist, or one of the letters to be signed for it."""

    __tablename__ = "registration_items"
    __table_args__ = (UniqueConstraint("registration_id", "key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    registration_id: Mapped[int] = mapped_column(ForeignKey("registrations.id"), index=True)
    key: Mapped[str] = mapped_column(String(80))  # the rule's key, with the person's where there is one for each: photo:p2
    position: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(200))
    help: Mapped[str | None] = mapped_column(String(400))
    person: Mapped[str | None] = mapped_column(String(12))
    must: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    private: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # Aadhaar: only for those who handle it
    photo: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    upload: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")  # goes on the portal, not only read by us
    paper: Mapped[str | None] = mapped_column(String(12))  # noc | undertaking | resolution | authority
    look: Mapped[list | None] = mapped_column(JSON)  # what the app looks for in it
    off: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # not needed any more, but a file has come
    status: Mapped[str] = mapped_column(String(10), default="missing", server_default="missing")  # missing | check | again | ok
    reply: Mapped[str | None] = mapped_column(String(300))  # what is wrong, for the client
    checked_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    draft_id: Mapped[int | None] = mapped_column(ForeignKey("drafts.id"))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # the letter, for signature


class RegFile(Base):
    """A file on a checklist item, kept encrypted, or one that stays in the work tracker. Of its text only what was found is kept."""

    __tablename__ = "registration_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("registration_items.id"), index=True)
    filename: Mapped[str] = mapped_column(String(300))
    storage_key: Mapped[str | None] = mapped_column(String(300))  # none: it is in the work tracker
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(10), default="reading", server_default="reading")  # reading | ready
    found: Mapped[dict | None] = mapped_column(JSON)  # app.registration.check
    tracker_file_id: Mapped[int | None] = mapped_column(ForeignKey("registration_tracker_files.id"), index=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"))
    uploaded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    uploaded_by_portal: Mapped[int | None] = mapped_column(ForeignKey("portal_users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RegTrackerFile(Base):
    """A file attached to the registration in the work tracker. Only that it is there: the file itself stays there. One that can't be
    placed by its name or text waits for a person."""

    __tablename__ = "registration_tracker_files"
    __table_args__ = (UniqueConstraint("firm_id", "tracker_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    registration_id: Mapped[int] = mapped_column(ForeignKey("registrations.id"), index=True)
    tracker_id: Mapped[int] = mapped_column(Integer)  # the file's number there
    label: Mapped[str] = mapped_column(String(200))  # the document it was attached to there
    filename: Mapped[str] = mapped_column(String(300))
    key: Mapped[str] = mapped_column(String(400))  # encrypted: opens this one file there
    size: Mapped[int] = mapped_column(Integer)
    private: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # an Aadhaar by its name
    state: Mapped[str] = mapped_column(String(10), default="new", server_default="new")  # new | sorting | placed | aside
    tried: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # it was read, and the app could not tell
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---- proposals (app.proposals) ----------------------------------------------------------------------------------------
class ProposalList(Base):
    """What the firm's work tracker offers to choose from: its services, clients and people. One row a firm."""

    __tablename__ = "proposal_lists"
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), primary_key=True)
    data: Mapped[dict | None] = mapped_column(JSON)
    at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    seeded: Mapped[bool] = mapped_column(Boolean, default=False)  # the first firm details and packages were put in once


class ProposalEntity(Base):
    """A firm that proposals are issued by. Its bank account and UPI ID are kept encrypted."""

    __tablename__ = "proposal_entities"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    prefix: Mapped[str] = mapped_column(String(12))
    next_no: Mapped[int] = mapped_column(Integer, default=1)
    no_fy: Mapped[str | None] = mapped_column(String(7))  # the year next_no counts in
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    bank_enc: Mapped[str | None] = mapped_column(Text)
    pictures: Mapped[dict] = mapped_column(JSON, default=dict)  # logo, cover, intro, about, qr: storage keys
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProposalService(Base):
    """What the firm says about one of the tracker's services: scope, usual fee, documents."""

    __tablename__ = "proposal_services"
    __table_args__ = (UniqueConstraint("firm_id", "ref", name="uq_proposal_services_ref"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    ref: Mapped[str] = mapped_column(String(40))  # registration:3, onetime:5, recurring:7
    setup: Mapped[dict] = mapped_column(JSON, default=dict)


class ProposalPackage(Base):
    """A set of packages for one service, such as Basic, Standard and Premium."""

    __tablename__ = "proposal_packages"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Proposal(Base):
    __tablename__ = "proposals"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("proposal_entities.id"), index=True)
    number: Mapped[str] = mapped_column(String(40))
    data: Mapped[dict] = mapped_column(JSON, default=dict)  # as staff have it now
    rev: Mapped[int] = mapped_column(Integer, default=0)
    version: Mapped[int] = mapped_column(Integer, default=0)  # the last one sent; 0 = never sent
    status: Mapped[str] = mapped_column(String(12), default="draft")  # draft sent accepted declined withdrawn
    valid_until: Mapped[dt.date | None] = mapped_column(Date)  # of what was sent
    key_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    key_enc: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # of this version
    answer: Mapped[dict | None] = mapped_column(JSON)  # who accepted or declined, when, and what they chose
    answer_pdf: Mapped[str | None] = mapped_column(String(300))
    tracker: Mapped[dict | None] = mapped_column(JSON)  # the client and the tasks there, once accepted
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProposalVersion(Base):
    """What was sent, word for word. Never changed."""

    __tablename__ = "proposal_versions"
    __table_args__ = (UniqueConstraint("proposal_id", "version", name="uq_proposal_versions"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("proposals.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict] = mapped_column(JSON)
    entity: Mapped[dict] = mapped_column(JSON)
    bank_enc: Mapped[str | None] = mapped_column(Text)
    pdf_key: Mapped[str] = mapped_column(String(300))
    sent_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---- Payroll -----------------------------------------------------------------------------
class PaySettings(Base):
    """One company's payroll: its PF and ESI codes, which laws apply, and the ledgers of the salary entry."""

    __tablename__ = "pay_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), unique=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class PayEmployee(Base):
    __tablename__ = "pay_employees"
    __table_args__ = (UniqueConstraint("client_id", "code"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(120))
    state: Mapped[str] = mapped_column(String(60))  # where the person works: professional tax and welfare fund follow it
    joined: Mapped[dt.date] = mapped_column(Date)
    left: Mapped[dt.date | None] = mapped_column(Date)
    data: Mapped[dict] = mapped_column(JSON, default=dict)  # designation, gender, dob, email, mobile, and how PF, ESI and tax apply
    secret: Mapped[str | None] = mapped_column(Text)  # PAN, UAN, ESI number, bank account and IFSC, encrypted (app.core.crypto)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    salaries: Mapped[list["PaySalary"]] = relationship(cascade="all, delete-orphan", order_by="PaySalary.starts")


class PaySalary(Base):
    """What an employee is paid in a full month, from a date."""

    __tablename__ = "pay_salaries"
    __table_args__ = (UniqueConstraint("employee_id", "starts"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    employee_id: Mapped[int] = mapped_column(ForeignKey("pay_employees.id", ondelete="CASCADE"), index=True)
    starts: Mapped[dt.date] = mapped_column(Date)
    parts: Mapped[list] = mapped_column(JSON)  # [{kind, name, amount}], see app.payroll.engine.PART_KINDS


class PayMonth(Base):
    """A company's salary for one month: open, then calculated, then approved, which locks it."""

    __tablename__ = "pay_months"
    __table_args__ = (UniqueConstraint("client_id", "month"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    month: Mapped[dt.date] = mapped_column(Date)  # its first day
    status: Mapped[str] = mapped_column(String(12), default="open")
    totals: Mapped[dict | None] = mapped_column(JSON)  # set when approved
    company: Mapped[dict | None] = mapped_column(JSON)  # the settings as they were when approved
    done: Mapped[dict] = mapped_column(JSON, default=dict)  # what was paid or uploaded: {"pf": {at, by}}
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PayLine(Base):
    """One employee in one month: what was typed, and, once approved, what was paid."""

    __tablename__ = "pay_lines"
    __table_args__ = (UniqueConstraint("month_id", "employee_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    month_id: Mapped[int] = mapped_column(ForeignKey("pay_months.id", ondelete="CASCADE"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("pay_employees.id"), index=True)
    given: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict | None] = mapped_column(JSON)
    person: Mapped[str | None] = mapped_column(Text)  # the employee's details when approved, encrypted, for the payslip and files


class PayLeaveType(Base):
    """A kind of leave of one company. data: how it is given and what happens to the rest, see app.payroll.leave."""

    __tablename__ = "pay_leave_types"
    __table_args__ = (UniqueConstraint("client_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    off: Mapped[bool] = mapped_column(Boolean, default=False)  # no longer given, but used in the past


class PayLeave(Base):
    """Leave taken by one employee, always inside one month. paid, paid_also and lop are set when the month is approved, and stay."""

    __tablename__ = "pay_leaves"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("pay_employees.id"), index=True)
    type_id: Mapped[int] = mapped_column(ForeignKey("pay_leave_types.id"))
    also_id: Mapped[int | None] = mapped_column(ForeignKey("pay_leave_types.id"))  # where days over the balance are taken from first
    start: Mapped[dt.date] = mapped_column(Date)
    end: Mapped[dt.date] = mapped_column(Date)
    days: Mapped[Decimal] = mapped_column(Numeric(5, 1))
    waived: Mapped[Decimal] = mapped_column(Numeric(5, 1), default=0)  # loss of pay that is paid all the same
    reason: Mapped[str] = mapped_column(String(200), default="")
    waived_by: Mapped[str] = mapped_column(String(200), default="")
    note: Mapped[str] = mapped_column(String(200), default="")
    paid: Mapped[Decimal | None] = mapped_column(Numeric(5, 1))
    paid_also: Mapped[Decimal | None] = mapped_column(Numeric(5, 1))
    lop: Mapped[Decimal | None] = mapped_column(Numeric(5, 1))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PayLeaveCredit(Base):
    """Days given by hand, and the opening balance (one for each employee and type)."""

    __tablename__ = "pay_leave_credits"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("pay_employees.id"), index=True)
    type_id: Mapped[int] = mapped_column(ForeignKey("pay_leave_types.id"))
    day: Mapped[dt.date] = mapped_column(Date)
    days: Mapped[Decimal] = mapped_column(Numeric(6, 1))
    opening: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(String(200), default="")


class PayAttendance(Base):
    """One month of one company, day by day, for the muster roll. It does not change any salary."""

    __tablename__ = "pay_attendance"
    __table_args__ = (UniqueConstraint("client_id", "month"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    month: Mapped[dt.date] = mapped_column(Date)
    marks: Mapped[dict] = mapped_column(JSON, default=dict)  # {employee id: {day: code}}, only the days that were changed by hand
    overtime: Mapped[dict] = mapped_column(JSON, default=dict)  # {employee id: hours}
    days: Mapped[dict | None] = mapped_column(JSON)  # {employee id: [a code for each day]} as it was confirmed
    confirmed_by: Mapped[str | None] = mapped_column(String(200))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PayLetter(Base):
    """An offer, appointment or promotion letter. Once given, the words stay as they were given."""

    __tablename__ = "pay_letters"
    __table_args__ = (UniqueConstraint("client_id", "number"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("pay_employees.id", ondelete="SET NULL"), index=True)  # none on an offer, till the person is added
    kind: Mapped[str] = mapped_column(String(12))  # offer | appointment | promotion
    number: Mapped[int | None] = mapped_column(Integer)  # none for one given on paper, outside the app
    name: Mapped[str] = mapped_column(String(120), default="")
    status: Mapped[str] = mapped_column(String(10), default="draft")  # draft | given | accepted | declined | paper
    data: Mapped[dict] = mapped_column(JSON, default=dict)  # what is typed for this letter, see app.payroll.letters.FIELDS
    content: Mapped[str | None] = mapped_column(Text)  # the letter as given, encrypted
    changed_pay: Mapped[bool] = mapped_column(Boolean, default=False)  # a promotion that also changed the post and salary in Payroll
    filename: Mapped[str | None] = mapped_column(String(255))  # the signed copy
    storage_key: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    given_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PayRule(Base):
    """A firm's own rule for a state, or a built-in one it has checked (app.payroll.rules)."""

    __tablename__ = "pay_rules"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # pt | lwf | minwage
    state: Mapped[str] = mapped_column(String(60))
    starts: Mapped[dt.date | None] = mapped_column(Date)
    data: Mapped[dict] = mapped_column(JSON)
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str | None] = mapped_column(String(500))
    note: Mapped[str | None] = mapped_column(String(300))
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RocCompany(Base):
    """The company record a company secretary works from. What changes in the life of the company is a RocEvent."""

    __tablename__ = "roc_companies"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), unique=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)  # app.roc.record.COMPANY


class RocPerson(Base):
    """A shareholder, director or partner of one company: a person or a body corporate."""

    __tablename__ = "roc_people"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    folio: Mapped[str | None] = mapped_column(String(20))  # given with the first shares or contribution
    data: Mapped[dict] = mapped_column(JSON, default=dict)  # app.roc.record.PERSON
    pan: Mapped[str | None] = mapped_column(Text)  # encrypted (app.core.crypto)


class RocEvent(Base):
    """One change, such as an allotment or a new director. A confirmed one is never altered or deleted: a mistake is cancelled with the reason, and entered again."""

    __tablename__ = "roc_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # app.roc.record.KINDS
    on: Mapped[dt.date] = mapped_column(Date)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    source: Mapped[str] = mapped_column(String(10), default="app")  # app | upload | mca
    pos: Mapped[int | None] = mapped_column(Integer)  # the order of confirming, for changes of the same day. None on a draft
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    confirmed_by: Mapped[str | None] = mapped_column(String(200))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[str | None] = mapped_column(String(200))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(String(500))


class RocFile(Base):
    """A signed paper: of a change, or a signed page of a register."""

    __tablename__ = "roc_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("roc_events.id", ondelete="CASCADE"), index=True)
    register: Mapped[str | None] = mapped_column(String(20))
    filename: Mapped[str] = mapped_column(String(255))
    storage_key: Mapped[str] = mapped_column(String(300))
    added_by: Mapped[str | None] = mapped_column(String(200))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RocDone(Base):
    """Something that was due and is done: a form filed with its SRN, or certificates given."""

    __tablename__ = "roc_done"
    __table_args__ = (UniqueConstraint("client_id", "key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    key: Mapped[str] = mapped_column(String(40))  # app.roc.due
    srn: Mapped[str | None] = mapped_column(String(30))
    on: Mapped[dt.date] = mapped_column(Date)
    by: Mapped[str | None] = mapped_column(String(200))


class RocRule(Base):
    """What the firm has set over the built-in list of forms (app.roc.due.FORMS): later last dates, and when it was checked."""

    __tablename__ = "roc_rules"
    __table_args__ = (UniqueConstraint("firm_id", "key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    key: Mapped[str] = mapped_column(String(20))
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_by: Mapped[str | None] = mapped_column(String(200))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RocYear(Base):
    """What a company's annual filing of one year is made from: the answers, the figures, and the parts of the Board's Report changed by hand."""

    __tablename__ = "roc_years"
    __table_args__ = (UniqueConstraint("client_id", "fy"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    fy: Mapped[str] = mapped_column(String(7))
    data: Mapped[dict] = mapped_column(JSON, default=dict)  # {answers, figures, words}, app.roc.yearly


class RocMeeting(Base):
    """A Board or general meeting with its agenda and minutes. It counts as held only through its confirmed RocEvent."""

    __tablename__ = "roc_meetings"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    type: Mapped[str] = mapped_column(String(5))  # Board | AGM | EGM
    on: Mapped[dt.date] = mapped_column(Date)
    fy: Mapped[str | None] = mapped_column(String(7))  # of an AGM, and of the Board meeting that approves the accounts
    data: Mapped[dict] = mapped_column(JSON, default=dict)  # app.roc.yearly.Meet
    event_id: Mapped[int | None] = mapped_column(ForeignKey("roc_events.id", ondelete="SET NULL"), index=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RocWork(Base):
    """One piece of work that a company goes through now and then, such as a share transfer. Its Board meeting is the one with it on the agenda."""

    __tablename__ = "roc_works"
    id: Mapped[int] = mapped_column(primary_key=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # transfer
    data: Mapped[dict] = mapped_column(JSON, default=dict)  # {deal: app.roc.deals.Deal, pinned: numbers told to the Board, refused: who and when}
    event_id: Mapped[int | None] = mapped_column(ForeignKey("roc_events.id", ondelete="SET NULL"), index=True)  # its entry in the company record
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
