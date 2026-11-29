"""Bills from GSTR-2B: a batch can come from the GST portal's 2B file instead of bill files.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-29
"""
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE bill_batches ADD COLUMN IF NOT EXISTS source varchar(10) NOT NULL DEFAULT 'files'")
    op.execute("ALTER TABLE bill_batches ADD COLUMN IF NOT EXISTS source_upload_id int REFERENCES uploads(id)")


def downgrade() -> None:
    op.execute("ALTER TABLE bill_batches DROP COLUMN IF EXISTS source_upload_id")
    op.execute("ALTER TABLE bill_batches DROP COLUMN IF EXISTS source")
