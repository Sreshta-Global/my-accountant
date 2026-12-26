"""Clients' contacts, the firm's mailbox for bills, and what comes in through it.

Revision ID: 0043
Revises: 0042
"""

from alembic import op

from app.models import ClientContact, InboundFile, InboundItem, Mailbox

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"
TABLES = (ClientContact, Mailbox, InboundItem, InboundFile)


def upgrade() -> None:
    op.execute("ALTER TABLE portal_docs ADD COLUMN IF NOT EXISTS via VARCHAR(10)")
    op.execute("ALTER TABLE portal_docs ADD COLUMN IF NOT EXISTS sender VARCHAR(254)")
    bind = op.get_bind()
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
    op.execute("ALTER TABLE portal_docs DROP COLUMN IF EXISTS sender")
    op.execute("ALTER TABLE portal_docs DROP COLUMN IF EXISTS via")
