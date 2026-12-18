"""Zoho Locations on the org, and which location each GSTIN's documents are posted under.

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-10
"""
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # IF NOT EXISTS: a fresh database already has these from the initial create_all
    op.execute("ALTER TABLE orgs ADD COLUMN IF NOT EXISTS locations JSON")
    op.execute("ALTER TABLE orgs ADD COLUMN IF NOT EXISTS gst_locations JSON")


def downgrade() -> None:
    op.drop_column("orgs", "gst_locations")
    op.drop_column("orgs", "locations")
