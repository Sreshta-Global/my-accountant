"""Audit: Zoho documents read for the checks, audit runs and findings, LUT settings, credit rules.

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-29
"""
from alembic import op

from app.models import ZohoDoc, AuditRun, AuditFinding, AuditSetting, ItcRule

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"
MODELS = (ZohoDoc, AuditRun, AuditFinding, AuditSetting, ItcRule)  # dependency order


def upgrade() -> None:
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
