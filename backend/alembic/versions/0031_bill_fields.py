"""Bills carry Zoho's other bill fields: order/reference number, bill discount (amount or %, before or after tax),
reverse charge for uploaded bills, and the Zoho location (branch). Line discounts and ITC eligibility live in lines.

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-21
"""
from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE bills ADD COLUMN IF NOT EXISTS reference_no VARCHAR(100)")
    op.execute("ALTER TABLE bills ADD COLUMN IF NOT EXISTS discount NUMERIC(14, 2) NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE bills ADD COLUMN IF NOT EXISTS discount_percent NUMERIC(7, 4)")
    op.execute("ALTER TABLE bills ADD COLUMN IF NOT EXISTS discount_before_tax BOOLEAN NOT NULL DEFAULT true")
    op.execute("ALTER TABLE bills ADD COLUMN IF NOT EXISTS reverse_charge BOOLEAN")
    op.execute("ALTER TABLE bills ADD COLUMN IF NOT EXISTS location_id VARCHAR(40)")


def downgrade() -> None:
    for c in ("reference_no", "discount", "discount_percent", "discount_before_tax", "reverse_charge", "location_id"):
        op.execute(f"ALTER TABLE bills DROP COLUMN IF EXISTS {c}")
