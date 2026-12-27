"""How far messages have reached each person in a conversation.

Revision ID: 0048
Revises: 0047
"""

from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE chat_members ADD COLUMN IF NOT EXISTS delivered_id INTEGER NOT NULL DEFAULT 0")


def downgrade() -> None:
    op.execute("ALTER TABLE chat_members DROP COLUMN IF EXISTS delivered_id")
