"""Clients' own people in Messages, in groups made for that.

Revision ID: 0047
Revises: 0046
"""

from alembic import op

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE chat_groups ADD COLUMN IF NOT EXISTS with_client BOOLEAN NOT NULL DEFAULT false")
    for t in ("chat_members", "chat_messages"):
        op.execute(f"ALTER TABLE {t} ADD COLUMN IF NOT EXISTS portal_user_id INTEGER REFERENCES portal_users(id)")
        op.execute(f"ALTER TABLE {t} ALTER COLUMN user_id DROP NOT NULL")
        op.execute(f"ALTER TABLE {t} DROP CONSTRAINT IF EXISTS ck_{t}_one")
        op.execute(f"ALTER TABLE {t} ADD CONSTRAINT ck_{t}_one CHECK (num_nonnulls(user_id, portal_user_id) = 1)")
    # a fresh database already has these from the initial create_all, under the same names
    op.execute("CREATE INDEX IF NOT EXISTS ix_chat_members_portal_user_id ON chat_members (portal_user_id)")
    op.execute("ALTER TABLE chat_members DROP CONSTRAINT IF EXISTS chat_members_group_id_portal_user_id_key")
    op.execute("ALTER TABLE chat_members ADD CONSTRAINT chat_members_group_id_portal_user_id_key UNIQUE (group_id, portal_user_id)")


def downgrade() -> None:
    op.execute("DELETE FROM chat_files WHERE group_id IN (SELECT id FROM chat_groups WHERE with_client)")
    for t in ("chat_messages", "chat_members"):
        op.execute(f"DELETE FROM {t} WHERE group_id IN (SELECT id FROM chat_groups WHERE with_client)")
        op.execute(f"ALTER TABLE {t} DROP COLUMN IF EXISTS portal_user_id CASCADE")
        op.execute(f"ALTER TABLE {t} ALTER COLUMN user_id SET NOT NULL")
    op.execute("DELETE FROM chat_groups WHERE with_client")
    op.execute("ALTER TABLE chat_groups DROP COLUMN IF EXISTS with_client")
