"""Messages among staff, with designations and each client's reporting partner.

Revision ID: 0046
Revises: 0045
"""

from alembic import op

from app.models import ChatFile, ChatGroup, ChatMember, ChatMessage

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"
TABLES = (ChatGroup, ChatMember, ChatMessage, ChatFile)


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS designation VARCHAR(60)")
    op.execute("ALTER TABLE clients ADD COLUMN IF NOT EXISTS partner_id INTEGER REFERENCES users(id)")
    for m in TABLES:
        m.__table__.create(bind, checkfirst=True)  # a fresh database already has them from the initial create_all
        t = m.__tablename__
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {t}")
        op.execute(f"CREATE POLICY tenant_isolation ON {t} USING ({IS_ADMIN} OR firm_id = {FIRM}) WITH CHECK ({IS_ADMIN} OR firm_id = {FIRM})")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO myacc_app")
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO myacc_app")


def downgrade() -> None:
    bind = op.get_bind()
    for m in reversed(TABLES):
        m.__table__.drop(bind, checkfirst=True)
    op.execute("ALTER TABLE clients DROP COLUMN IF EXISTS partner_id")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS designation")
