"""Zoho Books connection: firm API client, org connections, write log; Zoho ids on bank lines and open items.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-29
"""
from alembic import op

from app.models import ZohoApp, ZohoConnection, ZohoPost

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"
MODELS = (ZohoApp, ZohoConnection, ZohoPost)


def upgrade() -> None:
    op.execute("ALTER TABLE bank_sessions ADD COLUMN IF NOT EXISTS source varchar(10) NOT NULL DEFAULT 'file'")
    op.execute("ALTER TABLE bank_sessions ALTER COLUMN statement_upload_id DROP NOT NULL")
    op.execute("ALTER TABLE bank_sessions ALTER COLUMN statement_profile_id DROP NOT NULL")
    op.execute("ALTER TABLE bank_lines ADD COLUMN IF NOT EXISTS external_id varchar(60)")
    op.execute("ALTER TABLE bank_open_items ADD COLUMN IF NOT EXISTS external_id varchar(60)")
    op.execute("ALTER TABLE bank_open_items ADD COLUMN IF NOT EXISTS party_external_id varchar(60)")
    bind = op.get_bind()
    for m in MODELS:
        m.__table__.create(bind, checkfirst=True)
        t = m.__tablename__
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"""
            DO $$ BEGIN
              IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = '{t}' AND policyname = 'tenant_isolation') THEN
                CREATE POLICY tenant_isolation ON {t} USING ({IS_ADMIN} OR firm_id = {FIRM}) WITH CHECK ({IS_ADMIN} OR firm_id = {FIRM});
              END IF;
            END $$;""")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO myacc_app")
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO myacc_app")


def downgrade() -> None:
    for m in reversed(MODELS):
        m.__table__.drop(op.get_bind(), checkfirst=True)
