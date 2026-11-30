"""A company not registered under GST (no GSTIN; bills are checked by its name, GST is part of the cost).

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-30
"""
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE clients ADD COLUMN IF NOT EXISTS gst_unregistered boolean NOT NULL DEFAULT false")


def downgrade() -> None:
    op.execute("ALTER TABLE clients DROP COLUMN IF EXISTS gst_unregistered")
