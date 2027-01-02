"""ROC: the yearly work of a private limited company, and its meetings.

Revision ID: 0065
Revises: 0064
"""

from alembic import op

from app.models import RocMeeting, RocYear

revision = "0065"
down_revision = "0064"
branch_labels = None
depends_on = None

TABLES = (RocYear, RocMeeting)
IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"


def upgrade() -> None:
    for m in TABLES:
        t = m.__tablename__
        m.__table__.create(op.get_bind(), checkfirst=True)  # a fresh database already has it from the initial create_all
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {t}")
        op.execute(f"CREATE POLICY tenant_isolation ON {t} USING ({IS_ADMIN} OR firm_id = {FIRM}) WITH CHECK ({IS_ADMIN} OR firm_id = {FIRM})")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO myacc_app")
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO myacc_app")


def downgrade() -> None:
    for m in reversed(TABLES):
        m.__table__.drop(op.get_bind(), checkfirst=True)
