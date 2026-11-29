"""Input type, payment reference, deposit accounts.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-29

Written to be safe on databases created by 0001 at any point (0001 builds the
schema from the current models, so on a fresh database these objects may exist).
"""
from alembic import op

from app.models import DepositAccount

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"


def upgrade() -> None:
    bind = op.get_bind()
    DepositAccount.__table__.create(bind, checkfirst=True)
    op.execute("ALTER TABLE records ADD COLUMN IF NOT EXISTS payment_ref varchar(120)")
    op.execute("ALTER TABLE reco_sessions ADD COLUMN IF NOT EXISTS input_type varchar(1) NOT NULL DEFAULT 'A'")
    op.execute("ALTER TABLE reco_sessions ADD COLUMN IF NOT EXISTS deposit_account_id integer REFERENCES deposit_accounts(id)")
    op.execute("ALTER TABLE deposit_accounts ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE deposit_accounts FORCE ROW LEVEL SECURITY")
    op.execute(f"""
        DO $$ BEGIN
          IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'deposit_accounts' AND policyname = 'tenant_isolation') THEN
            CREATE POLICY tenant_isolation ON deposit_accounts USING ({IS_ADMIN} OR firm_id = {FIRM}) WITH CHECK ({IS_ADMIN} OR firm_id = {FIRM});
          END IF;
        END $$;""")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON deposit_accounts TO myacc_app")
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO myacc_app")


def downgrade() -> None:
    op.execute("ALTER TABLE reco_sessions DROP COLUMN IF EXISTS deposit_account_id")
    op.execute("ALTER TABLE reco_sessions DROP COLUMN IF EXISTS input_type")
    op.execute("ALTER TABLE records DROP COLUMN IF EXISTS payment_ref")
    op.execute("DROP TABLE IF EXISTS deposit_accounts")
