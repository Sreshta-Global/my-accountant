"""A second firm shown beside the firm's own on the login page, such as a sister concern.

Revision ID: 0042
Revises: 0041
"""

from alembic import op

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE firms ADD COLUMN IF NOT EXISTS sister_name VARCHAR(200)")
    op.execute("ALTER TABLE firms ADD COLUMN IF NOT EXISTS sister_logo_url TEXT")
    # Sreshta's own; every other firm sets its own in Admin
    op.execute("UPDATE firms SET sister_name = 'M S H & Associates, Chartered Accountants', sister_logo_url = '/brand/msh-associates.png' "
               "WHERE slug = 'sreshta' AND sister_name IS NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE firms DROP COLUMN IF EXISTS sister_logo_url")
    op.execute("ALTER TABLE firms DROP COLUMN IF EXISTS sister_name")
