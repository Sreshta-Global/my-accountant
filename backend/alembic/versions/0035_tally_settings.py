"""Posting settings for a company kept in Tally (voucher types and the GST/TDS/round-off ledgers).

Revision ID: 0035
Revises: 0034
"""

from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE orgs ADD COLUMN IF NOT EXISTS tally_settings JSON")  # a fresh database gets it from the models


def downgrade() -> None:
    op.execute("ALTER TABLE orgs DROP COLUMN IF EXISTS tally_settings")
