"""GST audit per registration (GSTIN): ITC review lines, approvals and GSTR-9 figures carry the GSTIN they are for.

"" is the company's main GSTIN, so everything made before this stays the main GSTIN's.

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-13
"""
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

TABLES = {
    "itc_lines": ("uq_itc_lines_org_fy_key", "uq_itc_lines_org_reg_fy_key", "org_id, reg, fy, key"),
    "gst_approvals": ("uq_gst_approvals_org_fy_area", "uq_gst_approvals_org_reg_fy_area", "org_id, reg, fy, area"),
    "gst_annuals": ("uq_gst_annuals_org_fy", "uq_gst_annuals_org_reg_fy", "org_id, reg, fy"),
}


def upgrade() -> None:
    # IF NOT EXISTS: a fresh database already has these from the initial create_all
    for t, (old, new, cols) in TABLES.items():
        op.execute(f"ALTER TABLE {t} ADD COLUMN IF NOT EXISTS reg VARCHAR(15) NOT NULL DEFAULT ''")
        op.execute(f"ALTER TABLE {t} DROP CONSTRAINT IF EXISTS {old}")
        op.execute(f"ALTER TABLE {t} DROP CONSTRAINT IF EXISTS {new}")
        op.execute(f"ALTER TABLE {t} ADD CONSTRAINT {new} UNIQUE ({cols})")


def downgrade() -> None:
    for t, (old, new, cols) in TABLES.items():
        op.execute(f"ALTER TABLE {t} DROP CONSTRAINT IF EXISTS {new}")
        op.execute(f"ALTER TABLE {t} ADD CONSTRAINT {old} UNIQUE ({cols.replace('reg, ', '')})")
        op.execute(f"ALTER TABLE {t} DROP COLUMN reg")
