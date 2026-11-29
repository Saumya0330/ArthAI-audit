"""M7 journal entry testing: entry-score and profile output tables, and the 'percent' engagement-input type.

Revision ID: 0007
Revises: 0006
"""
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

_TYPES_BEFORE = ("text", "enum", "boolean", "money", "integer", "date", "table", "file")
_TYPES_AFTER = ("text", "enum", "boolean", "money", "integer", "percent", "date", "table", "file")


def _in(col: str, values) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


def _replace_type_check(types) -> None:
    op.execute("ALTER TABLE input_definition DROP CONSTRAINT IF EXISTS ck_input_definition_type")
    op.execute(f"ALTER TABLE input_definition ADD CONSTRAINT ck_input_definition_type CHECK ({_in('type', types)})")


def upgrade() -> None:
    _replace_type_check(_TYPES_AFTER)
    op.execute("""
    CREATE TABLE m7_entry_score (
        id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id      UUID NOT NULL REFERENCES firm(id),
        audit_run_id UUID NOT NULL REFERENCES audit_run(id),
        voucher_id   UUID NOT NULL REFERENCES voucher(id),
        voucher_key  TEXT NOT NULL,
        day          DATE NOT NULL,
        voucher_type TEXT NOT NULL,
        amount       NUMERIC(18,2) NOT NULL,
        attributes   TEXT[] NOT NULL,
        score        INTEGER NOT NULL,
        entered_by   TEXT
    )""")
    op.execute("CREATE INDEX ix_m7_entry_score_run_score ON m7_entry_score(audit_run_id, score DESC, voucher_key)")
    op.execute("""
    CREATE TABLE m7_profile (
        id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id          UUID NOT NULL REFERENCES firm(id),
        audit_run_id     UUID NOT NULL REFERENCES audit_run(id),
        reconciled       BOOLEAN NOT NULL,
        reconciliation   JSONB NOT NULL,
        population       JSONB NOT NULL,
        attribute_counts JSONB NOT NULL,
        notes            JSONB NOT NULL,
        benford          JSONB NOT NULL
    )""")
    op.execute("CREATE UNIQUE INDEX uq_m7_profile_run ON m7_profile(audit_run_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS m7_profile CASCADE")
    op.execute("DROP TABLE IF EXISTS m7_entry_score CASCADE")
    op.execute("DELETE FROM input_definition WHERE type = 'percent'")
    _replace_type_check(_TYPES_BEFORE)
