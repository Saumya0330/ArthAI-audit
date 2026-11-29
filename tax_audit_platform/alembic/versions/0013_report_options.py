"""Report options on the 3CA / 3CB report particulars: signing style (I / We), head office, number of branches, account type.

Revision ID: 0013
Revises: 0012
"""
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE report_particulars ADD COLUMN report_options JSONB NOT NULL DEFAULT '{}'::jsonb")


def downgrade() -> None:
    op.execute("ALTER TABLE report_particulars DROP COLUMN report_options")
