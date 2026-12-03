"""AI is on by default for a firm (firm_ai_settings.enabled defaults to true). Existing rows keep their saved value.

Revision ID: 0015
Revises: 0014
"""
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE firm_ai_settings ALTER COLUMN enabled SET DEFAULT true")


def downgrade() -> None:
    op.execute("ALTER TABLE firm_ai_settings ALTER COLUMN enabled SET DEFAULT false")
