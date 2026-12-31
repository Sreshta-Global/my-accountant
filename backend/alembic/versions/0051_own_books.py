"""Every client has a place for its books, with or without Zoho or Tally.

Adds one to the clients that have none, so that their files can be uploaded and worked on. Nothing is connected by this.

Revision ID: 0051
Revises: 0050
"""

from alembic import op

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SELECT set_config('app.platform_admin', 'on', true)")
    op.execute("INSERT INTO orgs (firm_id, client_id, name, provider, fy_start_month) SELECT c.firm_id, c.id, c.name, 'zoho', 4 FROM clients c"
               " WHERE NOT EXISTS (SELECT 1 FROM orgs o WHERE o.client_id = c.id) ORDER BY c.id")


def downgrade() -> None:
    pass  # they may hold work by now
