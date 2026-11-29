"""Zoho: remember the permissions each sign-in was granted, so a newer app can ask for a fresh sign-in.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-29
"""
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE zoho_logins ADD COLUMN IF NOT EXISTS scopes text")


def downgrade() -> None:
    op.execute("ALTER TABLE zoho_logins DROP COLUMN IF EXISTS scopes")
