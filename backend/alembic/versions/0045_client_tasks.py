"""Tasks that clients create in their login.

Revision ID: 0045
Revises: 0044
"""

from alembic import op

from app.models import ClientTask, ClientTaskFile

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"
TABLES = (ClientTask, ClientTaskFile)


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
