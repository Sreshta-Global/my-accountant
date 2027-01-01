"""A logo for each client, printed on its payslips and letters.

Revision ID: 0061
Revises: 0060
"""

from alembic import op

revision = "0061"
down_revision = "0060"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE clients ADD COLUMN IF NOT EXISTS logo_key VARCHAR(300)")  # a fresh database already has it from the initial create_all


def downgrade() -> None:
    op.execute("ALTER TABLE clients DROP COLUMN IF EXISTS logo_key")
