"""Zoho: several sign-ins per firm (e.g. one Zoho account on the US data center, another on India); each link
remembers which sign-in reaches its organization.

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-29
"""
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SELECT set_config('app.platform_admin', 'on', true)")  # row-level security hides rows otherwise
    op.execute("ALTER TABLE zoho_logins DROP CONSTRAINT IF EXISTS zoho_logins_firm_id_key")
    op.execute("""
        DO $$ DECLARE r record; BEGIN
          FOR r IN SELECT c.conname FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid
                   WHERE t.relname = 'zoho_logins' AND c.contype = 'u' LOOP
            EXECUTE format('ALTER TABLE zoho_logins DROP CONSTRAINT %I', r.conname);
          END LOOP;
        END $$;""")
    op.execute("CREATE INDEX IF NOT EXISTS ix_zoho_logins_firm_id ON zoho_logins (firm_id)")
    op.execute("ALTER TABLE zoho_logins ADD COLUMN IF NOT EXISTS label varchar(120)")
    op.execute("ALTER TABLE zoho_logins ADD COLUMN IF NOT EXISTS data_center varchar(10)")
    op.execute("""UPDATE zoho_logins SET data_center = CASE
        WHEN accounts_domain LIKE '%zoho.com.au' THEN 'au' WHEN accounts_domain LIKE '%zoho.com' THEN 'com'
        WHEN accounts_domain LIKE '%zoho.in' THEN 'in' WHEN accounts_domain LIKE '%zoho.eu' THEN 'eu'
        WHEN accounts_domain LIKE '%zoho.jp' THEN 'jp' WHEN accounts_domain LIKE '%zohocloud.ca' THEN 'ca'
        WHEN accounts_domain LIKE '%zoho.sa' THEN 'sa' WHEN accounts_domain LIKE '%zoho.uk' THEN 'uk' END
        WHERE data_center IS NULL""")
    op.execute("ALTER TABLE zoho_connections ADD COLUMN IF NOT EXISTS login_id int REFERENCES zoho_logins(id) ON DELETE SET NULL")
    op.execute("""UPDATE zoho_connections c SET login_id = l.id FROM zoho_logins l
        WHERE l.firm_id = c.firm_id AND c.login_id IS NULL""")


def downgrade() -> None:
    op.execute("ALTER TABLE zoho_connections DROP COLUMN IF EXISTS login_id")
    op.execute("ALTER TABLE zoho_logins DROP COLUMN IF EXISTS data_center")
    op.execute("ALTER TABLE zoho_logins DROP COLUMN IF EXISTS label")
