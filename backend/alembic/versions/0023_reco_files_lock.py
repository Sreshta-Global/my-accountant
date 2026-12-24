"""Reco sessions: files can be locked by the user (after the Zoho sheet is downloaded) so nobody changes them.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-03
"""
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE reco_sessions ADD COLUMN IF NOT EXISTS files_locked_at timestamptz")
    op.execute("ALTER TABLE reco_sessions ADD COLUMN IF NOT EXISTS files_locked_by integer REFERENCES users(id)")


def downgrade() -> None:
    op.execute("ALTER TABLE reco_sessions DROP COLUMN IF EXISTS files_locked_by")
    op.execute("ALTER TABLE reco_sessions DROP COLUMN IF EXISTS files_locked_at")
