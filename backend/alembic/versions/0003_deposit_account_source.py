"""Deposit accounts remember their Zoho account type and ID.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-29
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE deposit_accounts ADD COLUMN IF NOT EXISTS account_type varchar(60)")
    op.execute("ALTER TABLE deposit_accounts ADD COLUMN IF NOT EXISTS external_account_id varchar(60)")


def downgrade() -> None:
    op.execute("ALTER TABLE deposit_accounts DROP COLUMN IF EXISTS external_account_id")
    op.execute("ALTER TABLE deposit_accounts DROP COLUMN IF EXISTS account_type")
