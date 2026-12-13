"""Zoho API allowance per company: the calls a day on its Zoho plan, and the calls the app made today.

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-13
"""
from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE orgs ADD COLUMN IF NOT EXISTS zoho_calls JSON")


def downgrade() -> None:
    op.execute("ALTER TABLE orgs DROP COLUMN IF EXISTS zoho_calls")
