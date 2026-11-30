"""TDS as set up in Zoho: the org's TDS rates, the TDS on each bill, what was used before per supplier, the vendor's default.

Revision ID: 0016
Revises: 0015
Create Date: 2026-11-30
"""
from alembic import op

from app.models import TdsTax

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"


def upgrade() -> None:
    bind = op.get_bind()
    TdsTax.__table__.create(bind, checkfirst=True)
    t = TdsTax.__tablename__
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
    # a fresh database already has these (the first revision creates the tables from the current models)
    op.execute("ALTER TABLE bills ADD COLUMN IF NOT EXISTS tds_tax_id integer REFERENCES tds_taxes(id)")
    op.execute("ALTER TABLE bill_memory ADD COLUMN IF NOT EXISTS tds_tax_id integer REFERENCES tds_taxes(id)")
    op.execute("ALTER TABLE vendors ADD COLUMN IF NOT EXISTS tds_external_id varchar(60)")


def downgrade() -> None:
    op.execute("ALTER TABLE vendors DROP COLUMN IF EXISTS tds_external_id")
    op.execute("ALTER TABLE bill_memory DROP COLUMN IF EXISTS tds_tax_id")
    op.execute("ALTER TABLE bills DROP COLUMN IF EXISTS tds_tax_id")
    TdsTax.__table__.drop(op.get_bind(), checkfirst=True)
