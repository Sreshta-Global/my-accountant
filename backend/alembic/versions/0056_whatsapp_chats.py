"""WhatsApp chats in Messages.

Revision ID: 0056
Revises: 0055
"""

from alembic import op

from app.models import WaTemplate

revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"
MESSAGE = {"wa_status": "VARCHAR(10)", "wa_id": "VARCHAR(200)", "wa_req": "VARCHAR(200)", "wa_at": "TIMESTAMPTZ", "wa_note": "VARCHAR(300)", "wa_template": "JSON"}


def upgrade() -> None:
    op.execute("ALTER TABLE wa_accounts ADD COLUMN IF NOT EXISTS asked_at TIMESTAMPTZ")
    op.execute("ALTER TABLE wa_messages ADD COLUMN IF NOT EXISTS chat_message_id INTEGER REFERENCES chat_messages(id) ON DELETE SET NULL")
    op.execute("ALTER TABLE chat_groups ADD COLUMN IF NOT EXISTS wa_phone VARCHAR(15)")
    op.execute("ALTER TABLE chat_groups ADD COLUMN IF NOT EXISTS wa_last_in TIMESTAMPTZ")
    op.execute("ALTER TABLE chat_groups ADD COLUMN IF NOT EXISTS wa_off BOOLEAN NOT NULL DEFAULT false")
    op.execute("ALTER TABLE chat_groups ALTER COLUMN created_by DROP NOT NULL")
    op.execute("ALTER TABLE chat_groups DROP CONSTRAINT IF EXISTS uq_chat_groups_wa")
    op.execute("ALTER TABLE chat_groups ADD CONSTRAINT uq_chat_groups_wa UNIQUE (firm_id, wa_phone)")
    for c, t in MESSAGE.items():
        op.execute(f"ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS {c} {t}")
    op.execute("CREATE INDEX IF NOT EXISTS ix_chat_messages_wa ON chat_messages (firm_id, wa_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_chat_messages_wa_req ON chat_messages (firm_id, wa_req)")
    op.execute("ALTER TABLE chat_messages DROP CONSTRAINT IF EXISTS ck_chat_messages_one")
    op.execute("ALTER TABLE chat_messages DROP CONSTRAINT IF EXISTS ck_chat_messages_who")
    op.execute("ALTER TABLE chat_messages ADD CONSTRAINT ck_chat_messages_who CHECK "
               "(num_nonnulls(user_id, portal_user_id) = 1 OR (wa_status IS NOT NULL AND portal_user_id IS NULL))")
    t = WaTemplate.__tablename__
    WaTemplate.__table__.create(op.get_bind(), checkfirst=True)  # a fresh database already has it from the initial create_all
    op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {t}")
    op.execute(f"CREATE POLICY tenant_isolation ON {t} USING ({IS_ADMIN} OR firm_id = {FIRM}) WITH CHECK ({IS_ADMIN} OR firm_id = {FIRM})")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO myacc_app")
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO myacc_app")


def downgrade() -> None:
    WaTemplate.__table__.drop(op.get_bind(), checkfirst=True)
    op.execute("ALTER TABLE wa_messages DROP COLUMN IF EXISTS chat_message_id")
    op.execute("ALTER TABLE wa_accounts DROP COLUMN IF EXISTS asked_at")
    op.execute("DELETE FROM chat_files WHERE group_id IN (SELECT id FROM chat_groups WHERE wa_phone IS NOT NULL)")
    op.execute("DELETE FROM chat_messages WHERE group_id IN (SELECT id FROM chat_groups WHERE wa_phone IS NOT NULL)")
    op.execute("DELETE FROM chat_members WHERE group_id IN (SELECT id FROM chat_groups WHERE wa_phone IS NOT NULL)")
    op.execute("DELETE FROM chat_groups WHERE wa_phone IS NOT NULL")
    op.execute("ALTER TABLE chat_messages DROP CONSTRAINT IF EXISTS ck_chat_messages_who")
    for c in MESSAGE:
        op.execute(f"ALTER TABLE chat_messages DROP COLUMN IF EXISTS {c}")
    op.execute("ALTER TABLE chat_messages ADD CONSTRAINT ck_chat_messages_one CHECK (num_nonnulls(user_id, portal_user_id) = 1)")
    for c in ("wa_phone", "wa_last_in", "wa_off"):
        op.execute(f"ALTER TABLE chat_groups DROP COLUMN IF EXISTS {c}")
    op.execute("ALTER TABLE chat_groups ALTER COLUMN created_by SET NOT NULL")
