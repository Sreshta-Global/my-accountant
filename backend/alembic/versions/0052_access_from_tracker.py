"""The work tracker's list of who opens which client.

tracker_keys.access holds the users and clients that follow it: {"users": [ids], "clients": [ids]}; null = not in use.

Revision ID: 0052
Revises: 0051
"""

from alembic import op

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE tracker_keys ADD COLUMN IF NOT EXISTS access JSON")


def downgrade() -> None:
    op.drop_column("tracker_keys", "access")
