"""Signing in with the work tracker.

Revision ID: 0055
Revises: 0054
"""

from alembic import op

from app.models import TrackerSignin

revision = "0055"
down_revision = "0054"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"


def upgrade() -> None:
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS tracker_user_id INTEGER")
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS tracker_login BOOLEAN")
    t = TrackerSignin.__tablename__
    TrackerSignin.__table__.create(op.get_bind(), checkfirst=True)  # a fresh database already has it from the initial create_all
    op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {t}")
    op.execute(f"CREATE POLICY tenant_isolation ON {t} USING ({IS_ADMIN} OR firm_id = {FIRM}) WITH CHECK ({IS_ADMIN} OR firm_id = {FIRM})")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO myacc_app")
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO myacc_app")


def downgrade() -> None:
    TrackerSignin.__table__.drop(op.get_bind(), checkfirst=True)
    op.drop_column("users", "tracker_login")
    op.drop_column("users", "tracker_user_id")
