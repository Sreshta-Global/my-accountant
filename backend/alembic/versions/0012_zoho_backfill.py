"""Zoho: fill the sign-in's data center and each link's sign-in for installs where 0011 ran without seeing the rows
(row-level security hid them from the migration).

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-29
"""
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SELECT set_config('app.platform_admin', 'on', true)")
    op.execute("""UPDATE zoho_logins SET data_center = CASE
        WHEN accounts_domain LIKE '%zoho.com.au' THEN 'au' WHEN accounts_domain LIKE '%zoho.com' THEN 'com'
        WHEN accounts_domain LIKE '%zoho.in' THEN 'in' WHEN accounts_domain LIKE '%zoho.eu' THEN 'eu'
        WHEN accounts_domain LIKE '%zoho.jp' THEN 'jp' WHEN accounts_domain LIKE '%zohocloud.ca' THEN 'ca'
        WHEN accounts_domain LIKE '%zoho.sa' THEN 'sa' WHEN accounts_domain LIKE '%zoho.uk' THEN 'uk' END
        WHERE data_center IS NULL""")
    # a link goes to the firm's sign-in that sees its organization (the only one, on installs that had one)
    op.execute("""UPDATE zoho_connections c SET login_id = l.id FROM zoho_logins l
        WHERE l.firm_id = c.firm_id AND c.login_id IS NULL
          AND (SELECT count(*) FROM zoho_logins x WHERE x.firm_id = c.firm_id) = 1""")


def downgrade() -> None:
    pass
