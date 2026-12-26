"""TDS check (Audit > Income Tax): a company's ledger mapping and settings, and the firm's own TDS limits and rates.

Revision ID: 0036
Revises: 0035
"""

from alembic import op

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE orgs ADD COLUMN IF NOT EXISTS tds_settings JSON")  # a fresh database gets it from the models
    op.execute("ALTER TABLE firms ADD COLUMN IF NOT EXISTS tds_rates JSON")


def downgrade() -> None:
    op.execute("ALTER TABLE orgs DROP COLUMN IF EXISTS tds_settings")
    op.execute("ALTER TABLE firms DROP COLUMN IF EXISTS tds_rates")
