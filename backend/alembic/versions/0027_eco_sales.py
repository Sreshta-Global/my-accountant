"""Marketplace sales: credit notes and order ids on sales invoices; settings, settlements and payouts.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-10
"""
from alembic import op

from app.models import EcoPayout, EcoSettings, EcoSettlement

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"


def upgrade() -> None:
    # IF NOT EXISTS: a fresh database already has these from the initial create_all
    op.execute("ALTER TABLE sales_invoices ADD COLUMN IF NOT EXISTS doc_type VARCHAR(12) NOT NULL DEFAULT 'invoice'")
    op.execute("ALTER TABLE sales_invoices ADD COLUMN IF NOT EXISTS ref_invoice_no VARCHAR(60)")
    op.execute("ALTER TABLE sales_invoices ADD COLUMN IF NOT EXISTS order_id VARCHAR(100)")
    op.execute("ALTER TABLE sales_invoices ADD COLUMN IF NOT EXISTS marketplace VARCHAR(30)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_sales_invoices_order_id ON sales_invoices (order_id)")
    bind = op.get_bind()
    for model in (EcoSettings, EcoSettlement, EcoPayout):
        model.__table__.create(bind, checkfirst=True)
        t = model.__tablename__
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
    bind = op.get_bind()
    for model in (EcoPayout, EcoSettlement, EcoSettings):
        model.__table__.drop(bind, checkfirst=True)
    op.drop_index("ix_sales_invoices_order_id", "sales_invoices")
    for c in ("marketplace", "order_id", "ref_invoice_no", "doc_type"):
        op.drop_column("sales_invoices", c)
