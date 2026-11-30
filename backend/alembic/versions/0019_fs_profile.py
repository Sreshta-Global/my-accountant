"""Details printed on a company's financial statements: identification number, address, auditor, partners/directors.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-01
"""
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE clients ADD COLUMN IF NOT EXISTS fs_profile jsonb")


def downgrade() -> None:
    op.execute("ALTER TABLE clients DROP COLUMN IF EXISTS fs_profile")
