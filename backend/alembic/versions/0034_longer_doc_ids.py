"""Room for Tally's voucher ids (GUIDs of 45+ characters) where documents are referred to by their books id.

Revision ID: 0034
Revises: 0033
"""

import sqlalchemy as sa
from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("audit_findings", "zoho_id", type_=sa.String(120), existing_type=sa.String(40), existing_nullable=True)
    op.alter_column("zoho_docs", "zoho_id", type_=sa.String(120), existing_type=sa.String(40), existing_nullable=False)


def downgrade() -> None:
    op.alter_column("zoho_docs", "zoho_id", type_=sa.String(40), existing_type=sa.String(120), existing_nullable=False)
    op.alter_column("audit_findings", "zoho_id", type_=sa.String(40), existing_type=sa.String(120), existing_nullable=True)
