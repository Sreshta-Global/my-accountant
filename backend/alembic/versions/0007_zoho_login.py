"""Zoho: one sign-in per firm listing all its Zoho organizations; each app org links to one of them.

Replaces the per-org sign-in of 0006. No live connections existed, so zoho_connections is rebuilt.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-29
"""
from alembic import op

from app.models import ZohoConnection, ZohoLogin

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"


def _secure(t: str) -> None:
    op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute(f"""
        DO $$ BEGIN
          IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = '{t}' AND policyname = 'tenant_isolation') THEN
            CREATE POLICY tenant_isolation ON {t} USING ({IS_ADMIN} OR firm_id = {FIRM}) WITH CHECK ({IS_ADMIN} OR firm_id = {FIRM});
          END IF;
        END $$;""")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO myacc_app")


def upgrade() -> None:
    bind = op.get_bind()
    ZohoLogin.__table__.create(bind, checkfirst=True)
    _secure("zoho_logins")
    op.execute("DROP TABLE IF EXISTS zoho_connections CASCADE")
    ZohoConnection.__table__.create(bind)
    _secure("zoho_connections")
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO myacc_app")


def downgrade() -> None:
    ZohoLogin.__table__.drop(op.get_bind(), checkfirst=True)
