"""Suggestions: the account on a vendor's recent Zoho bills, and which bills a person has already saved.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-29
"""
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE vendors ADD COLUMN IF NOT EXISTS history json")
    op.execute("ALTER TABLE bills ADD COLUMN IF NOT EXISTS edited boolean NOT NULL DEFAULT false")


def downgrade() -> None:
    op.execute("ALTER TABLE bills DROP COLUMN IF EXISTS edited")
    op.execute("ALTER TABLE vendors DROP COLUMN IF EXISTS history")
