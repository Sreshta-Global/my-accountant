"""Files attached to a GST registration in the work tracker.

Revision ID: 0054
Revises: 0053
"""

from alembic import op

from app.models import RegTrackerFile

revision = "0054"
down_revision = "0053"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"


def upgrade() -> None:
    t = RegTrackerFile.__tablename__
    RegTrackerFile.__table__.create(op.get_bind(), checkfirst=True)  # a fresh database already has it from the initial create_all
    op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {t}")
    op.execute(f"CREATE POLICY tenant_isolation ON {t} USING ({IS_ADMIN} OR firm_id = {FIRM}) WITH CHECK ({IS_ADMIN} OR firm_id = {FIRM})")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO myacc_app")
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO myacc_app")
    op.execute(f"ALTER TABLE registration_files ADD COLUMN IF NOT EXISTS tracker_file_id INTEGER REFERENCES {t} (id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_registration_files_tracker_file_id ON registration_files (tracker_file_id)")
    op.execute("ALTER TABLE registration_files ALTER COLUMN storage_key DROP NOT NULL")


def downgrade() -> None:
    op.execute("DELETE FROM registration_files WHERE storage_key IS NULL")
    op.drop_column("registration_files", "tracker_file_id")
    op.alter_column("registration_files", "storage_key", nullable=False)
    RegTrackerFile.__table__.drop(op.get_bind(), checkfirst=True)
