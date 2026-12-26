"""Compliance status shared with clients by the firm's work tracker: its key, the matched clients and the items.

Revision ID: 0039
Revises: 0038
"""

from alembic import op

from app.models import ComplianceItem, TrackerClient, TrackerKey

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"
TABLES = (TrackerKey, TrackerClient, ComplianceItem)


def upgrade() -> None:
    bind = op.get_bind()
    for m in TABLES:
        m.__table__.create(bind, checkfirst=True)  # a fresh database already has them from the initial create_all
        t = m.__tablename__
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {t}")
        op.execute(f"CREATE POLICY tenant_isolation ON {t} USING ({IS_ADMIN} OR firm_id = {FIRM}) WITH CHECK ({IS_ADMIN} OR firm_id = {FIRM})")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO myacc_app")
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO myacc_app")


def downgrade() -> None:
    bind = op.get_bind()
    for m in reversed(TABLES):
        m.__table__.drop(bind, checkfirst=True)
