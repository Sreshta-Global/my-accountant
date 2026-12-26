"""Clients' own folders, and what happened to each file they sent: received, wanted again, saved, read into Bills or Sales, cleared.

Revision ID: 0040
Revises: 0039
"""

from alembic import op

from app.models import PortalFolder

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"
COLUMNS = ("folder_id int REFERENCES portal_folders(id)", "status varchar(10) NOT NULL DEFAULT 'sent'", "reply varchar(300)",
           "saved_at timestamptz", "used_in varchar(10)", "used_batch_id int", "cleared_at timestamptz")


def upgrade() -> None:
    op.execute("SELECT set_config('app.platform_admin', 'on', true)")  # row-level security hides rows otherwise
    t = PortalFolder.__tablename__
    PortalFolder.__table__.create(op.get_bind(), checkfirst=True)  # a fresh database already has it from the initial create_all
    op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {t}")
    op.execute(f"CREATE POLICY tenant_isolation ON {t} USING ({IS_ADMIN} OR firm_id = {FIRM}) WITH CHECK ({IS_ADMIN} OR firm_id = {FIRM})")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO myacc_app")
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO myacc_app")
    for c in COLUMNS:
        op.execute(f"ALTER TABLE portal_docs ADD COLUMN IF NOT EXISTS {c}")
    op.execute("CREATE INDEX IF NOT EXISTS ix_portal_docs_folder_id ON portal_docs (folder_id)")
    op.execute("""UPDATE portal_docs d SET status = 'received' FROM portal_requests r
        WHERE r.id = d.request_id AND r.status = 'accepted'""")


def downgrade() -> None:
    for c in COLUMNS:
        op.execute(f"ALTER TABLE portal_docs DROP COLUMN IF EXISTS {c.split()[0]}")
    PortalFolder.__table__.drop(op.get_bind(), checkfirst=True)
