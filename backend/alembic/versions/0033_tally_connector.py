"""Tally connector: connector keys, the queue of XML requests it runs, and each org's Tally company.

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-23
"""
from alembic import op

from app.models import TallyConnector, TallyJob

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"


def upgrade() -> None:
    # IF NOT EXISTS: a fresh database already has these from the initial create_all
    op.execute("ALTER TABLE orgs ADD COLUMN IF NOT EXISTS tally_company VARCHAR(250)")
    op.execute("ALTER TABLE orgs ADD COLUMN IF NOT EXISTS tally_sync JSON")
    bind = op.get_bind()
    for m in (TallyConnector, TallyJob):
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
    bind = op.get_bind()
    TallyJob.__table__.drop(bind, checkfirst=True)
    TallyConnector.__table__.drop(bind, checkfirst=True)
    op.execute("ALTER TABLE orgs DROP COLUMN IF EXISTS tally_sync")
    op.execute("ALTER TABLE orgs DROP COLUMN IF EXISTS tally_company")
