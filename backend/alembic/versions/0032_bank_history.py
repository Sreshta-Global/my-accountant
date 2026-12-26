"""Banking from every bank account at once, and what Zoho booked before (for suggestions and salaries).

bank_sessions.bank_account_id may be empty (a session over every account); each bank line then carries its account.
orgs.banking_settings holds the salary accounts and when Zoho's history was read; bank_history holds that history.

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-21
"""
from alembic import op

from app.models import BankHistory

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"


def upgrade() -> None:
    # IF NOT EXISTS: a fresh database already has these from the initial create_all
    op.execute("ALTER TABLE bank_sessions ALTER COLUMN bank_account_id DROP NOT NULL")
    op.execute("ALTER TABLE bank_lines ADD COLUMN IF NOT EXISTS bank_account_id INTEGER REFERENCES deposit_accounts(id)")
    op.execute("ALTER TABLE orgs ADD COLUMN IF NOT EXISTS banking_settings JSON")
    bind = op.get_bind()
    BankHistory.__table__.create(bind, checkfirst=True)
    t = BankHistory.__tablename__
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
    BankHistory.__table__.drop(op.get_bind(), checkfirst=True)
    op.execute("ALTER TABLE orgs DROP COLUMN IF EXISTS banking_settings")
    op.execute("ALTER TABLE bank_lines DROP COLUMN IF EXISTS bank_account_id")
