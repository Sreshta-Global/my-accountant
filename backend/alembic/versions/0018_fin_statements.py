"""Financial statements: the nature of each company, statement sets, trial balances, ledger mappings, adjustments.

Revision ID: 0018
Revises: 0017
Create Date: 2026-11-30
"""
from alembic import op

from app.models import FsAdjustment, FsMapping, FsSet, FsTrialBalance

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"
MODELS = (FsSet, FsTrialBalance, FsMapping, FsAdjustment)  # dependency order


def upgrade() -> None:
    op.execute("ALTER TABLE clients ADD COLUMN IF NOT EXISTS entity_type varchar(20)")
    op.execute("ALTER TABLE clients ADD COLUMN IF NOT EXISTS small_company boolean NOT NULL DEFAULT false")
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
    op.execute("ALTER TABLE clients DROP COLUMN IF EXISTS small_company")
    op.execute("ALTER TABLE clients DROP COLUMN IF EXISTS entity_type")
