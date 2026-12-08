"""ITC review lines with their statuses and the year's approvals (ITC review, GSTR-1).

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-08
"""
from alembic import op

from app.models import GstApproval, ItcLine

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"


def upgrade() -> None:
    bind = op.get_bind()
    for model in (ItcLine, GstApproval):
        model.__table__.create(bind, checkfirst=True)
        t = model.__tablename__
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
    GstApproval.__table__.drop(op.get_bind(), checkfirst=True)
    ItcLine.__table__.drop(op.get_bind(), checkfirst=True)
