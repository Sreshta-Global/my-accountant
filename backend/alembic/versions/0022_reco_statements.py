"""Reco: several statements per session (each with its payment modes and Deposit To), invoice grouping,
cash receipts recorded without a statement line, direct posting, and an optional invoice series per account.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-03
"""
from alembic import op

from app.models import RecoStatement

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

IS_ADMIN = "current_setting('app.platform_admin', true) = 'on'"
FIRM = "nullif(current_setting('app.firm_id', true), '')::int"


def upgrade() -> None:
    bind = op.get_bind()
    RecoStatement.__table__.create(bind, checkfirst=True)
    t = "reco_statements"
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
    op.execute("ALTER TABLE records ADD COLUMN IF NOT EXISTS statement_id integer REFERENCES reco_statements(id) ON DELETE CASCADE")
    op.execute("ALTER TABLE records ADD COLUMN IF NOT EXISTS invoice_key varchar(200)")
    op.execute("ALTER TABLE matches ADD COLUMN IF NOT EXISTS deposit_account_id integer REFERENCES deposit_accounts(id)")
    op.execute("ALTER TABLE matches ADD COLUMN IF NOT EXISTS deposit_to varchar(200)")
    op.execute("ALTER TABLE matches ADD COLUMN IF NOT EXISTS posted_at timestamptz")
    op.execute("ALTER TABLE deposit_accounts ADD COLUMN IF NOT EXISTS invoice_ref_regex varchar(200)")
    # Earlier sessions had one statement: the session's right file, its modes and its Deposit To.
    # Row-level security is forced on these tables even for the owner, so the backfill must see every firm's rows.
    op.execute("SELECT set_config('app.platform_admin', 'on', true)")
    op.execute("""
        INSERT INTO reco_statements (firm_id, client_id, session_id, position, upload_id, profile_id, modes, deposit_account_id, deposit_to)
        SELECT s.firm_id, s.client_id, s.id, 0, s.right_upload_id, s.right_profile_id,
               (s.rules_snapshot::jsonb -> 'left_modes')::json, s.deposit_account_id, s.deposit_to
        FROM reco_sessions s
        WHERE NOT EXISTS (SELECT 1 FROM reco_statements x WHERE x.session_id = s.id)""")
    op.execute("""
        UPDATE records r SET statement_id = x.id FROM reco_statements x
        WHERE r.session_id = x.session_id AND r.side = 'R' AND r.statement_id IS NULL""")
    op.execute("""
        UPDATE records SET invoice_key = coalesce(nullif(target_reference, ''), nullif(reference, ''), 'row ' || row_no)
        WHERE side = 'L' AND invoice_key IS NULL""")


def downgrade() -> None:
    op.execute("ALTER TABLE deposit_accounts DROP COLUMN IF EXISTS invoice_ref_regex")
    for c in ("posted_at", "deposit_to", "deposit_account_id"):
        op.execute(f"ALTER TABLE matches DROP COLUMN IF EXISTS {c}")
    for c in ("invoice_key", "statement_id"):
        op.execute(f"ALTER TABLE records DROP COLUMN IF EXISTS {c}")
    op.execute("DROP TABLE IF EXISTS reco_statements")
