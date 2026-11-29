"""Initial schema, row-level security and app-role grants.

Revision ID: 0001
Revises:
Create Date: 2026-11-29
"""
from alembic import op

from app.core.db import Base

# Frozen at the time of this revision; later tables get their policies in later revisions.
RLS_TABLES = ("clients", "orgs", "grants", "audit_events", "uploads", "jobs", "reco_sessions", "records",
              "matches", "match_items", "export_batches")
RLS_SHARED_TABLES = ("source_profiles", "rule_sets")

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

APP_ROLE = "myacc_app"
IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind)
    for t in RLS_TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        check = f"{IS_ADMIN} OR firm_id = {FIRM}"
        if t == "audit_events":  # failed logins of unknown users have no firm
            check += " OR firm_id IS NULL"
        op.execute(f"CREATE POLICY tenant_isolation ON {t} USING ({IS_ADMIN} OR firm_id = {FIRM}) WITH CHECK ({check})")
    for t in RLS_SHARED_TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {t} USING ({IS_ADMIN} OR firm_id IS NULL OR firm_id = {FIRM}) "
            f"WITH CHECK ({IS_ADMIN} OR firm_id = {FIRM})"
        )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}")
    op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")
    # The audit log is append-only for the application.
    op.execute(f"REVOKE UPDATE, DELETE ON audit_events FROM {APP_ROLE}")
    op.execute(f"REVOKE UPDATE, DELETE, INSERT ON alembic_version FROM {APP_ROLE}")


def downgrade() -> None:
    Base.metadata.drop_all(op.get_bind())
