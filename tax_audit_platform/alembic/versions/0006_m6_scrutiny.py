"""M6 transaction scrutiny: the cash summary output table and the 'integer' engagement-input type.

Revision ID: 0006
Revises: 0005
"""
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

_TYPES_BEFORE = ("text", "enum", "boolean", "money", "date", "table", "file")
_TYPES_AFTER = ("text", "enum", "boolean", "money", "integer", "date", "table", "file")


def _in(col: str, values) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


def _replace_type_check(types) -> None:
    op.execute("ALTER TABLE input_definition DROP CONSTRAINT IF EXISTS ck_input_definition_type")
    op.execute(f"ALTER TABLE input_definition ADD CONSTRAINT ck_input_definition_type CHECK ({_in('type', types)})")


def upgrade() -> None:
    _replace_type_check(_TYPES_AFTER)
    op.execute("""
    CREATE TABLE m6_cash_summary (
        id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id       UUID NOT NULL REFERENCES firm(id),
        audit_run_id  UUID NOT NULL REFERENCES audit_run(id),
        month         TEXT NOT NULL,
        head_code     TEXT NOT NULL,
        cash_payments NUMERIC(18,2) NOT NULL,
        cash_receipts NUMERIC(18,2) NOT NULL,
        bank_to_cash  NUMERIC(18,2) NOT NULL,
        cash_to_bank  NUMERIC(18,2) NOT NULL,
        voucher_count INTEGER NOT NULL
    )""")
    op.execute("CREATE INDEX ix_m6_cash_summary_run ON m6_cash_summary(audit_run_id, month, head_code)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS m6_cash_summary CASCADE")
    op.execute("DELETE FROM input_definition WHERE type = 'integer'")
    _replace_type_check(_TYPES_BEFORE)
