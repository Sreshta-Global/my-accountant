"""Books files uploaded for the audit, in place of reading Zoho through the API.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-04
"""
from alembic import op

from app.models import BooksFile

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"


def upgrade() -> None:
    bind = op.get_bind()
    BooksFile.__table__.create(bind, checkfirst=True)
    t = BooksFile.__tablename__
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
    BooksFile.__table__.drop(op.get_bind(), checkfirst=True)
