"""What the work tracker holds of a client, for its GST registrations: entity, CIN, contact, address and the directors or partners.

Revision ID: 0053
Revises: 0052
"""

from alembic import op

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE clients ADD COLUMN IF NOT EXISTS tracker_details JSON")


def downgrade() -> None:
    op.drop_column("clients", "tracker_details")
