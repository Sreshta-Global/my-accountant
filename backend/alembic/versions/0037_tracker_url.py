"""The firm's work tracker address, for the Work Tracker button in the menu.

Revision ID: 0037
Revises: 0036
"""

from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE firms ADD COLUMN IF NOT EXISTS tracker_url VARCHAR(300)")  # a fresh database gets it from the models


def downgrade() -> None:
    op.execute("ALTER TABLE firms DROP COLUMN IF EXISTS tracker_url")
