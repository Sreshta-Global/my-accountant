"""Fixed assets: quantity of each asset (units), as in the firm's register format.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-01
"""
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE fa_assets ADD COLUMN IF NOT EXISTS units numeric(12, 2)")


def downgrade() -> None:
    op.execute("ALTER TABLE fa_assets DROP COLUMN IF EXISTS units")
